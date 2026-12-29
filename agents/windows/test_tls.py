"""Windows CA chain tests; optional --network tests real loopback HTTPS. No store writes."""
import base64
import datetime as dt
import http.server
import json
import os
import ssl
import sys
import subprocess
import tempfile
import threading
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
from ipaddress import ip_address

ROOT = Path(__file__).resolve().parent
CSC = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
HARNESS = r"""
using System;
using System.IO;
using System.Net;
using System.Net.Security;
using System.Reflection;
using System.Security.Cryptography.X509Certificates;
class Test {
    static int Main(string[] args) {
        var assembly=Assembly.LoadFrom(args[0]);
        var agent=assembly.GetType("Agent");
        var decode=agent.GetMethod("DecodeCode",BindingFlags.Static|BindingFlags.NonPublic);
        var verify=agent.GetMethod("VerifyPrivateCa",BindingFlags.Static|BindingFlags.NonPublic);
        string[] config=(string[])decode.Invoke(null,new object[]{File.ReadAllText(args[1])});
        var ca=new X509Certificate2(Convert.FromBase64String(config[2]));
        if(args.Length>2) {
            var leaf=new X509Certificate2(args[2]);
            var intermediate=new X509Certificate2(args[3]);
            using(var presented=new X509Chain()) {
                presented.ChainPolicy.ExtraStore.Add(intermediate);
                presented.ChainPolicy.RevocationMode=X509RevocationMode.NoCheck;
                presented.Build(leaf);
                var errors=SslPolicyErrors.RemoteCertificateChainErrors;
                if(args[4]=="mismatch") errors|=SslPolicyErrors.RemoteCertificateNameMismatch;
                bool accepted=(bool)verify.Invoke(null,new object[]{leaf,presented,errors,ca});
                return accepted?0:1;
            }
        }
        ServicePointManager.SecurityProtocol=SecurityProtocolType.Tls12;
        var request=(HttpWebRequest)WebRequest.Create(config[0]);
        request.Proxy=null; request.Timeout=5000; request.AllowAutoRedirect=false;
        request.ServerCertificateValidationCallback=(s,c,ch,e)=>{ var ok=(bool)verify.Invoke(null,new object[]{c,ch,e,ca}); Console.WriteLine("TLS callback: "+e+" validated="+ok); return ok; };
        try { using(var response=(HttpWebResponse)request.GetResponse()) return response.StatusCode==HttpStatusCode.OK?0:2; }
        catch(WebException e) { Console.WriteLine(e.ToString()); return 1; }
    }
}
"""


def cert(name, issuer=None, ca=False, expired=False):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = dt.datetime.now(dt.timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(subject)
               .issuer_name(issuer[0].subject if issuer else subject)
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(now-dt.timedelta(days=3))
               .not_valid_after(now+dt.timedelta(days=-1 if expired else 3))
               .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
               .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
               .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key((issuer[1] if issuer else key).public_key()), critical=False))
    if not ca:
        builder=builder.add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address('127.0.0.1'))]),critical=False)
        builder=builder.add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),critical=False)
    return builder.sign(issuer[1] if issuer else key, hashes.SHA256()), key


def run():
    root=cert('Nexo test root',ca=True)
    intermediate=cert('Nexo intermediate',root,ca=True)
    wrong=cert('Different test root',ca=True)
    leaf=cert('127.0.0.1',intermediate)
    expired=cert('127.0.0.1',intermediate,expired=True)
    with tempfile.TemporaryDirectory() as directory:
        d=Path(directory)
        (d/'Harness.cs').write_text(HARNESS,encoding='utf-8')
        subprocess.run([str(CSC),'/nologo','/out:'+str(d/'Harness.exe'),str(d/'Harness.cs')],check=True)
        if '--network' not in sys.argv:
            (d/'intermediate.der').write_bytes(intermediate[0].public_bytes(serialization.Encoding.DER))
            for case,server_cert,trust,host,expect in [
                ('correct CA',leaf,root,'127.0.0.1',0),
                ('wrong CA',leaf,wrong,'127.0.0.1',1),
                ('wrong SAN',leaf,root,'localhost',1),
                ('expired leaf',expired,root,'127.0.0.1',1),
            ]:
                (d/'leaf.der').write_bytes(server_cert[0].public_bytes(serialization.Encoding.DER))
                code='NEXO1.'+base64.b64encode(json.dumps({'url':f'https://{host}:9443','token':'A'*43,'ca':base64.b64encode(trust[0].public_bytes(serialization.Encoding.DER)).decode()}).encode()).decode()
                (d/'code.txt').write_text(code)
                result=subprocess.run([str(d/'Harness.exe'),str(ROOT/'NexoIT-Agent-Setup.exe'),str(d/'code.txt'),str(d/'leaf.der'),str(d/'intermediate.der'),'mismatch' if host=='localhost' else 'valid'],timeout=20)
                assert result.returncode==expect,(case,result.returncode,expect)
                print(case,'PASS (chain validation)',flush=True)
            return
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200); self.send_header("Content-Length","2"); self.end_headers(); self.wfile.write(b'ok')
            def log_message(self,*args): pass
        for case,server_cert,trust,host,expect in [
            ('correct CA',leaf,root,'127.0.0.1',0),
            ('wrong CA',leaf,wrong,'127.0.0.1',1),
            ('wrong SAN',leaf,root,'localhost',1),
            ('expired leaf',expired,root,'127.0.0.1',1),
        ]:
            (d/'server.pem').write_bytes(server_cert[0].public_bytes(serialization.Encoding.PEM)+intermediate[0].public_bytes(serialization.Encoding.PEM))
            (d/'key.pem').write_bytes(server_cert[1].private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
            with http.server.HTTPServer(('127.0.0.1',0),Handler) as server:
                context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                context.load_cert_chain(d/'server.pem',d/'key.pem')
                server.socket=context.wrap_socket(server.socket,server_side=True)
                thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
                try:
                    code='NEXO1.'+base64.b64encode(json.dumps({'url':f'https://{host}:{server.server_port}','token':'A'*43,'ca':base64.b64encode(trust[0].public_bytes(serialization.Encoding.DER)).decode()}).encode()).decode()
                    (d/'code.txt').write_text(code)
                    result=subprocess.run([str(d/'Harness.exe'),str(ROOT/'NexoIT-Agent-Setup.exe'),str(d/'code.txt')],timeout=20)
                    assert result.returncode==expect,(case,result.returncode,expect)
                    print(case,'PASS',flush=True)
                finally:
                    server.shutdown();thread.join()
if __name__=='__main__': run()

