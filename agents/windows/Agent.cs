using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Security;
using System.Management;
using System.Globalization;
using System.ComponentModel;
using System.Security.Cryptography.X509Certificates;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;
using System.Drawing;

// One binary serves as installer and the scheduled read-only inventory collector.
static class Agent {
    const string Version="1.0.4";
    const string TaskName="NexoIT Inventory Agent";
    static readonly string InstallDir=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),"NexoIT Agent");
    static readonly string DataDir=Path.Combine(InstallDir,"private");
    static readonly string Exe=Path.Combine(InstallDir,"NexoITAgent.exe");
    static readonly string Config=Path.Combine(DataDir,"config.bin");
    static readonly string LogFile=Path.Combine(DataDir,"last-result.log");
    static readonly string UninstallKey=@"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\NexoITAgent";
    [StructLayout(LayoutKind.Sequential)] struct Memory { public uint Length,Load; public ulong Total,Available,Page,PageAvailable,Virtual,VirtualAvailable,Extended; }
    [DllImport("kernel32.dll")] static extern bool GlobalMemoryStatusEx(ref Memory m);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode)] static extern bool MoveFileEx(string existing,string target,int flags);
    static string RegistryText(string path,string name) {
        using(var k=Registry.LocalMachine.OpenSubKey(path)) { return k==null ? "" : Convert.ToString(k.GetValue(name,"")); }
    }
    static string Clip(string s,int n) {
        var result=new StringBuilder();
        foreach(char c in s??"") if(!Char.IsControl(c) && result.Length<n) result.Append(c);
        return result.ToString().Trim();
    }
    static bool Valid(string url,string token) {
        Uri u; return Uri.TryCreate(url,UriKind.Absolute,out u) && u.Scheme=="https" && String.IsNullOrEmpty(u.UserInfo) && String.IsNullOrEmpty(u.Query) && String.IsNullOrEmpty(u.Fragment) && u.AbsolutePath=="/" && System.Text.RegularExpressions.Regex.IsMatch(token,@"^[A-Za-z0-9_-]{43}$");
    }
    // The provisioning code is supplied by the administrator, not learned from an
    // unauthenticated TLS connection. The CA is scoped to this application.
    static string[] DecodeCode(string code) {
        if(!code.StartsWith("NEXO1.",StringComparison.Ordinal) || code.Length>100000) throw new ArgumentException("Código de instalação inválido.");
        var json=new JavaScriptSerializer();
        var data=json.DeserializeObject(Encoding.UTF8.GetString(Convert.FromBase64String(code.Substring(6)))) as Dictionary<string,object>;
        if(data==null || !data.ContainsKey("url") || !data.ContainsKey("token") || !data.ContainsKey("ca")) throw new ArgumentException("Código de instalação inválido.");
        string url=data["url"] as string, token=data["token"] as string, ca=data["ca"] as string;
        if(url==null || token==null || ca==null || !Valid(url,token)) throw new ArgumentException("Endereço ou token inválido.");
        if(ca.Length>0) using(var root=new X509Certificate2(Convert.FromBase64String(ca))) {
            bool isCa=false;
            foreach(X509Extension ext in root.Extensions)
                if(ext is X509BasicConstraintsExtension && ((X509BasicConstraintsExtension)ext).CertificateAuthority) isCa=true;
            if(!isCa || root.HasPrivateKey) throw new ArgumentException("A CA da instância é inválida.");
        }
        return new[]{url,token,ca};
    }
    static bool VerifyPrivateCa(X509Certificate certificate,X509Chain presented,SslPolicyErrors errors,X509Certificate2 root) {
        // Host/IP mismatch or missing peer certificate is never accepted.
        if(certificate==null || (errors & ~SslPolicyErrors.RemoteCertificateChainErrors)!=SslPolicyErrors.None) return false;
        using(var leaf=new X509Certificate2(certificate))
        using(var chain=new X509Chain()) {
            chain.ChainPolicy.ExtraStore.Add(root);
            if(presented!=null) foreach(X509ChainElement item in presented.ChainElements)
                chain.ChainPolicy.ExtraStore.Add(item.Certificate);
            // Caddy's private CA has no public CRL. Trust only the exact supplied
            // root; keep validity dates, certificate purposes and signatures enforced.
            chain.ChainPolicy.RevocationMode=X509RevocationMode.NoCheck;
            chain.ChainPolicy.VerificationFlags=X509VerificationFlags.AllowUnknownCertificateAuthority;
            chain.ChainPolicy.ApplicationPolicy.Add(new Oid("1.3.6.1.5.5.7.3.1"));
            if(!chain.Build(leaf) || chain.ChainElements.Count<2) return false;
            foreach(X509ChainStatus status in chain.ChainStatus)
                if((status.Status & ~X509ChainStatusFlags.UntrustedRoot)!=X509ChainStatusFlags.NoError) return false;
            byte[] actual=chain.ChainElements[chain.ChainElements.Count-1].Certificate.RawData, expected=root.RawData;
            if(actual.Length!=expected.Length) return false;
            for(int i=0;i<actual.Length;i++) if(actual[i]!=expected[i]) return false;
            return true;
        }
    }
    static void ProtectDirectory() {
        Directory.CreateDirectory(InstallDir);
        if((File.GetAttributes(InstallDir)&FileAttributes.ReparsePoint)!=0) throw new IOException("Pasta de instalação inválida.");
        Directory.CreateDirectory(DataDir);
        if((File.GetAttributes(DataDir)&FileAttributes.ReparsePoint)!=0) throw new IOException("Pasta de configuração inválida.");
        var acl=new DirectorySecurity();
        acl.SetAccessRuleProtection(true,false);
        foreach(var sid in new[]{WellKnownSidType.LocalSystemSid,WellKnownSidType.BuiltinAdministratorsSid})
            acl.AddAccessRule(new FileSystemAccessRule(new SecurityIdentifier(sid,null),FileSystemRights.FullControl,InheritanceFlags.ContainerInherit|InheritanceFlags.ObjectInherit,PropagationFlags.None,AccessControlType.Allow));
        Directory.SetAccessControl(DataDir,acl);
    }
    static int Schedule(string arguments) {
        using(var p=Process.Start(new ProcessStartInfo(Path.Combine(Environment.SystemDirectory,"schtasks.exe"),arguments){UseShellExecute=false,CreateNoWindow=true})) { p.WaitForExit(); return p.ExitCode; }
    }
    // Read-only WMI projections. Missing/unsupported providers produce an empty
    // section rather than invalidating the whole report. Limits bound payload size.
    static List<Dictionary<string,object>> Query(string scope,string cls,string fields) {
        var rows=new List<Dictionary<string,object>>();
        try {
            var opt=new EnumerationOptions(){Timeout=TimeSpan.FromSeconds(4),ReturnImmediately=true,Rewindable=false};
            var connection=new ManagementScope(scope,new ConnectionOptions(){Timeout=TimeSpan.FromSeconds(4)});
            using(var search=new ManagementObjectSearcher(connection,new ObjectQuery("SELECT "+fields+" FROM "+cls),opt))
            using(var found=search.Get()) {
                foreach(ManagementObject obj in found) {
                    using(obj) {
                        var row=new Dictionary<string,object>();
                        foreach(string field in fields.Split(',')) try { row[field]=obj[field]; } catch {}
                        rows.Add(row);
                    }
                    if(rows.Count>=24) break;
                }
            }
        } catch {}
        return rows;
    }
    static object Val(Dictionary<string,object> row,string key) { object value; return row.TryGetValue(key,out value)?value:null; }
    static string Text(Dictionary<string,object> row,string key) { return Clip(Convert.ToString(Val(row,key),CultureInfo.InvariantCulture),160); }
    static ulong Num(Dictionary<string,object> row,string key) { try { ulong v=Convert.ToUInt64(Val(row,key)); return v<=(1UL<<60)?v:0; } catch { return 0; } }
    static Dictionary<string,object> First(List<Dictionary<string,object>> rows) { return rows.Count>0?rows[0]:new Dictionary<string,object>(); }
    static string FirmwareText(string value) {
        string lower=value.Trim().ToLowerInvariant();
        return lower=="" || lower=="none" || lower=="unknown" || lower=="default string" || lower=="to be filled by o.e.m." || lower=="not specified" || lower=="no asset tag" || lower=="system serial number" || lower=="0" ? "" : value;
    }
    static string MemoryType(ulong code) {
        switch(code) {case 17:return "SDRAM";case 20:return "DDR";case 21:return "DDR2";case 24:return "DDR3";case 26:return "DDR4";case 27:return "LPDDR";case 28:return "LPDDR2";case 29:return "LPDDR3";case 30:return "LPDDR4";case 34:return "DDR5";case 35:return "LPDDR5";default:return "";}
    }
    static string Bus(ulong code) {
        switch(code){case 1:return "SCSI";case 3:return "ATA";case 7:return "USB";case 8:return "RAID";case 10:return "SAS";case 11:return "SATA";case 12:return "SD";case 13:return "MMC";case 17:return "NVMe";default:return "";}
    }
    static string EDID(object value) {
        var array=value as Array; if(array==null) return "";
        var text=new StringBuilder(); foreach(object c in array) { try { char ch=Convert.ToChar(c); if(ch!=0 && !Char.IsControl(ch)) text.Append(ch); } catch {} }
        return Clip(text.ToString(),160);
    }
    static Dictionary<string,object> Collect() {
        const string cim=@"root\cimv2", wmi=@"root\wmi";
        const string nt=@"SOFTWARE\Microsoft\Windows NT\CurrentVersion", bios=@"HARDWARE\DESCRIPTION\System\BIOS";
        Memory m=new Memory(); m.Length=(uint)Marshal.SizeOf(typeof(Memory)); if(!GlobalMemoryStatusEx(ref m)) throw new InvalidOperationException();
        var cpu=First(Query(cim,"Win32_Processor","Name,NumberOfCores,NumberOfLogicalProcessors,MaxClockSpeed"));
        var system=First(Query(cim,"Win32_ComputerSystem","Manufacturer,Model,PCSystemType"));
        var osInfo=First(Query(cim,"Win32_OperatingSystem","Caption,BuildNumber,Version"));
        var biosInfo=First(Query(cim,"Win32_BIOS","SerialNumber,SMBIOSBIOSVersion"));
        var enclosure=First(Query(cim,"Win32_SystemEnclosure","SMBIOSAssetTag"));
        string build=Text(osInfo,"BuildNumber"); if(build=="") build=RegistryText(nt,"CurrentBuildNumber");
        string os=Text(osInfo,"Caption"); if(os=="") os=RegistryText(nt,"ProductName");
        int buildNumber;
        if(Int32.TryParse(build,out buildNumber) && buildNumber>=22000 && os.IndexOf("Windows 10",StringComparison.OrdinalIgnoreCase)>=0) os=os.Replace("Windows 10","Windows 11");
        string release=RegistryText(nt,"DisplayVersion"); if(release=="") release=RegistryText(nt,"ReleaseId");
        string osVersion=Clip((release+" "+(build==""?"":"Build "+build)).Trim(),160);
        string cpuName=Text(cpu,"Name"); if(cpuName=="") cpuName=RegistryText(@"HARDWARE\DESCRIPTION\System\CentralProcessor\0","ProcessorNameString");
        string model=Text(system,"Model"); if(model=="") model=RegistryText(bios,"SystemProductName");
        string maker=Text(system,"Manufacturer"); if(maker=="") maker=RegistryText(bios,"SystemManufacturer");
        ulong pcType=Num(system,"PCSystemType");
        var report=new Dictionary<string,object>{{"schema_version",2},{"agent_version",Version},{"hostname",Clip(Environment.MachineName,120)},{"os",Clip(os,160)},{"os_version",osVersion},{"cpu",Clip(cpuName,160)},{"model",Clip(model,160)},{"manufacturer",Clip(maker,160)},{"computer_type",pcType==2?"Notebook":pcType==1?"Desktop":pcType==3?"Workstation":pcType==4?"Servidor":""},{"serial_number",FirmwareText(Text(biosInfo,"SerialNumber"))},{"asset_tag",FirmwareText(Text(enclosure,"SMBIOSAssetTag"))},{"motherboard",Clip(RegistryText(bios,"BaseBoardManufacturer")+" "+RegistryText(bios,"BaseBoardProduct"),160)},{"bios_version",Text(biosInfo,"SMBIOSBIOSVersion")},{"architecture",Environment.Is64BitOperatingSystem?"x64":"x86"},{"ram_bytes",m.Total},{"disk_bytes",new DriveInfo(Path.GetPathRoot(Environment.SystemDirectory)).TotalSize},{"cpu_cores",Num(cpu,"NumberOfCores")},{"cpu_threads",Num(cpu,"NumberOfLogicalProcessors")},{"cpu_mhz",Num(cpu,"MaxClockSpeed")}};
        var ram=new List<Dictionary<string,object>>();
        foreach(var row in Query(cim,"Win32_PhysicalMemory","Capacity,Manufacturer,PartNumber,SMBIOSMemoryType,ConfiguredClockSpeed,Speed,DeviceLocator")) {
            ulong size=Num(row,"Capacity"), speed=Num(row,"ConfiguredClockSpeed"); if(speed==0) speed=Num(row,"Speed");
            if(size>0) ram.Add(new Dictionary<string,object>{{"capacity_bytes",size},{"manufacturer",Text(row,"Manufacturer")},{"model",Text(row,"PartNumber")},{"technology",MemoryType(Num(row,"SMBIOSMemoryType"))},{"speed_mhz",speed},{"slot",Text(row,"DeviceLocator")}});
        }
        report["ram_modules"]=ram;
        var disks=new List<Dictionary<string,object>>();
        foreach(var row in Query(@"root\Microsoft\Windows\Storage","MSFT_PhysicalDisk","FriendlyName,SerialNumber,MediaType,BusType,Size")) {
            ulong size=Num(row,"Size"), media=Num(row,"MediaType"); if(size==0) continue;
            disks.Add(new Dictionary<string,object>{{"model",Text(row,"FriendlyName")},{"serial_number",Text(row,"SerialNumber")},{"technology",media==4?"SSD":media==3?"HDD":media==5?"SCM":""},{"interface",Bus(Num(row,"BusType"))},{"capacity_bytes",size}});
        }
        if(disks.Count==0) foreach(var row in Query(cim,"Win32_DiskDrive","Model,SerialNumber,InterfaceType,Size")) {
            ulong size=Num(row,"Size"); if(size>0) disks.Add(new Dictionary<string,object>{{"model",Text(row,"Model")},{"serial_number",Text(row,"SerialNumber")},{"interface",Text(row,"InterfaceType")},{"capacity_bytes",size}});
        }
        report["disks"]=disks;
        var gpus=new List<Dictionary<string,object>>();
        foreach(var row in Query(cim,"Win32_VideoController","Name,DriverVersion")) if(Text(row,"Name")!="") gpus.Add(new Dictionary<string,object>{{"model",Text(row,"Name")},{"driver",Text(row,"DriverVersion")}});
        report["gpus"]=gpus;
        var monitors=new List<Dictionary<string,object>>();
        var modes=new Dictionary<string,string>();
        foreach(var row in Query(wmi,"WmiMonitorListedSupportedSourceModes","InstanceName,Active,PreferredMonitorSourceModeIndex,MonitorSourceModes")) {
            try {
                if(!object.Equals(Val(row,"Active"),true)) continue;
                var list=Val(row,"MonitorSourceModes") as Array; int index=Convert.ToInt32(Val(row,"PreferredMonitorSourceModeIndex"));
                if(list==null || index<0 || index>=list.Length) continue;
                var mode=list.GetValue(index) as ManagementBaseObject; if(mode==null) continue;
                var width=Convert.ToUInt32(mode["HorizontalActivePixels"]); var height=Convert.ToUInt32(mode["VerticalActivePixels"]);
                if(width>0 && height>0) modes[Text(row,"InstanceName")]=width+"x"+height;
            } catch {}
        }
        foreach(var row in Query(wmi,"WmiMonitorID","InstanceName,Active,ManufacturerName,UserFriendlyName,SerialNumberID")) {
            if(!object.Equals(Val(row,"Active"),true)) continue;
            string mode; modes.TryGetValue(Text(row,"InstanceName"),out mode);
            monitors.Add(new Dictionary<string,object>{{"manufacturer",EDID(Val(row,"ManufacturerName"))},{"model",EDID(Val(row,"UserFriendlyName"))},{"serial_number",EDID(Val(row,"SerialNumberID"))},{"resolution",mode??""}});
        }
        report["monitors"]=monitors;
        return report;
    }
    // Return only safe diagnostics: never write the URL, token or server response to logs.
    static int RecordResult(int code,string message,out string result) {
        result=message;
        try { File.WriteAllText(LogFile,DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss")+" | "+code+" | "+message+Environment.NewLine,Encoding.UTF8); } catch {}
        return code;
    }
    static int RunAgent(bool preview,out string result) {
        result="";
        try {
            var json=new JavaScriptSerializer(); string body=json.Serialize(Collect());
            if(preview) { Console.WriteLine(body); return 0; }
            string[] config=Encoding.UTF8.GetString(ProtectedData.Unprotect(File.ReadAllBytes(Config),null,DataProtectionScope.LocalMachine)).Split('\n');
            if((config.Length!=2 && config.Length!=3) || !Valid(config[0],config[1])) return RecordResult(1,"CONFIG: URL ou token inválido.",out result);
            ServicePointManager.SecurityProtocol=SecurityProtocolType.Tls12;
            var request=(HttpWebRequest)WebRequest.Create(config[0].TrimEnd('/')+"/api/inventory/report/");
            if(config.Length==3 && config[2].Length>0) {
                var root=new X509Certificate2(Convert.FromBase64String(config[2]));
                request.ServerCertificateValidationCallback=(sender,cert,chain,errors)=>VerifyPrivateCa(cert,chain,errors,root);
            }
            request.Method="POST";request.AllowAutoRedirect=false;request.Timeout=20000;request.ReadWriteTimeout=20000;
            request.Headers[HttpRequestHeader.Authorization]="Bearer "+config[1];request.ContentType="application/json";
            byte[] data=Encoding.UTF8.GetBytes(body);request.ContentLength=data.Length;
            using(var stream=request.GetRequestStream()) stream.Write(data,0,data.Length);
            using(var response=(HttpWebResponse)request.GetResponse())
            using(var reader=new StreamReader(response.GetResponseStream())) {
                if(response.StatusCode!=HttpStatusCode.OK) return RecordResult(1,"HTTP "+(int)response.StatusCode+": confira o endereço do painel.",out result);
                char[] buffer=new char[1024]; int count=reader.ReadBlock(buffer,0,buffer.Length);
                var reply=json.DeserializeObject(new string(buffer,0,count)) as Dictionary<string,object>;
                if(reply!=null && reply.ContainsKey("ok") && object.Equals(reply["ok"],true))
                    return RecordResult(0,"Sucesso: inventário recebido pelo NexoIT (HTTP 200).",out result);
                return RecordResult(1,"RESPOSTA: o servidor não confirmou o inventário.",out result);
            }
        } catch(WebException e) {
            using(var response=e.Response as HttpWebResponse) {
                if(response!=null) {
                    int status=(int)response.StatusCode;
                    return RecordResult(1,"HTTP "+status+": "+(status==401?"token inválido, revogado ou dispositivo excluído.":"confira o endereço e o funcionamento do painel."),out result);
                }
            }
            if(e.Status==WebExceptionStatus.TrustFailure || e.Status==WebExceptionStatus.SecureChannelFailure)
                return RecordResult(1,"TLS: certificado HTTPS não confiável ou conexão TLS inválida. Confira se o código foi gerado na instância correta e se o certificado está válido.",out result);
            return RecordResult(1,"REDE ("+e.Status+"): confira o endereço, a conexão e o firewall.",out result);
        } catch(CryptographicException) {
            return RecordResult(1,"CONFIG: não foi possível ler a credencial local. Reinstale o agente.",out result);
        } catch(Exception) {
            return RecordResult(1,"COLETA: não foi possível coletar os dados ou interpretar a resposta. Confira a configuração.",out result);
        }
    }
    static int Install(string url,string token,string ca,out string result) {
        if(!Valid(url,token)) throw new ArgumentException("Informe uma URL HTTPS sem caminho e o token do dispositivo.");
        ProtectDirectory(); Directory.CreateDirectory(InstallDir);
        string self=Application.ExecutablePath;
        if(!String.Equals(self,Exe,StringComparison.OrdinalIgnoreCase)) {
            // An existing scheduled run may be using the installed binary.
            Schedule("/End /TN \""+TaskName+"\"");
            File.Copy(self,Exe,true);
        }
        byte[] encrypted=ProtectedData.Protect(Encoding.UTF8.GetBytes(url+"\n"+token+"\n"+ca),null,DataProtectionScope.LocalMachine);
        File.WriteAllBytes(Config,encrypted);
        if(File.Exists(LogFile)) File.Delete(LogFile);
        if(Schedule("/Create /TN \""+TaskName+"\" /TR \"\\\""+Exe+"\\\" --run\" /SC MINUTE /MO 15 /RU SYSTEM /F")!=0) throw new Exception("Não foi possível criar a tarefa.");
        using(var key=Registry.LocalMachine.CreateSubKey(UninstallKey)) {
            key.SetValue("DisplayName","NexoIT Agent");key.SetValue("DisplayVersion",Version);key.SetValue("Publisher","NexoIT");key.SetValue("UninstallString","\""+Exe+"\" --uninstall");key.SetValue("InstallLocation",InstallDir);
        }
        // Run as SYSTEM, just like the recurring collection. Wait for a fresh result
        // from the installed agent rather than treating schtasks /Run as delivery.
        int launch=Schedule("/Run /TN \""+TaskName+"\"");
        var wait=Stopwatch.StartNew();
        while(wait.Elapsed.TotalSeconds<120) {
            try {
                if(File.Exists(LogFile)) {
                    string line=File.ReadAllText(LogFile,Encoding.UTF8);
                    string[] parts=line.Split(new[]{" | "},3,StringSplitOptions.None);
                    if(parts.Length==3 && line.EndsWith(Environment.NewLine) && (parts[1]=="0" || parts[1]=="1")) {
                        result=parts[2].Trim(); return parts[1]=="0"?0:1;
                    }
                }
            } catch(IOException) {}
            System.Threading.Thread.Sleep(250);
        }
        result="TAREFA: nenhum resultado recebido em 120 segundos (schtasks: "+launch+"). Confira o Agendador de Tarefas.";
        return 1;
    }
    static void Uninstall() {
        if(MessageBox.Show("Remover o agente e sua configuração local?","NexoIT Agent",MessageBoxButtons.YesNo,MessageBoxIcon.Question)!=DialogResult.Yes) return;
        Schedule("/End /TN \""+TaskName+"\""); Schedule("/Delete /TN \""+TaskName+"\" /F");
        if(File.Exists(Config)) File.Delete(Config);
        if(File.Exists(LogFile)) File.Delete(LogFile);
        Registry.LocalMachine.DeleteSubKeyTree(UninstallKey,false);
        if(File.Exists(Exe)) { if(String.Equals(Application.ExecutablePath,Exe,StringComparison.OrdinalIgnoreCase)) MoveFileEx(Exe,null,4); else File.Delete(Exe); }
        if(Directory.Exists(DataDir)&&Directory.GetFileSystemEntries(DataDir).Length==0) Directory.Delete(DataDir);
        MessageBox.Show("Agente removido. Se necessário, o executável será removido após reiniciar.","NexoIT Agent");
    }
    [STAThread] static int Main(string[] args) {
        string result;
        if(args.Length>0 && args[0]=="--run") return RunAgent(false,out result);
        if(args.Length>0 && args[0]=="--preview") return RunAgent(true,out result);
        Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false);
        if(args.Length>0 && args[0]=="--uninstall") { Uninstall();return 0; }
        Application.Run(BuildInstallerForm(data=>{
            string message;
            int status=Install(data[0],data[1],data[2],out message);
            return new object[]{status,message};
        }));
        return 0;
    }
    static Form BuildInstallerForm(Func<string[],object[]> installWork) {
        // The main form has explicit setup, progress and completion states.
        // Installation runs on a worker so the window stays responsive during WMI/TLS.
        var form=new Form(){Text="NexoIT | Instalação do agente",ClientSize=new Size(520,364),AutoScaleMode=AutoScaleMode.Font,StartPosition=FormStartPosition.CenterScreen,FormBorderStyle=FormBorderStyle.FixedDialog,MaximizeBox=false,Font=new Font("Segoe UI",9),BackColor=Color.White};
        var title=new Label(){Text="Instalar agente de inventário",Font=new Font("Segoe UI",16,FontStyle.Bold),AutoSize=true,Location=new Point(24,20)};
        var subtitle=new Label(){Text="Envia inventário a cada 15 minutos. Não executa comandos remotos.",Location=new Point(26,60),Size=new Size(468,42)};
        var codeLabel=new Label(){Text="Código de instalação (copie do painel NexoIT)",AutoSize=true,Location=new Point(26,109)};
        var code=new TextBox(){Location=new Point(26,132),Width=468,UseSystemPasswordChar=true,MaxLength=100000};
        string setupHint=File.Exists(Config)?"Para atualizar o agente existente, deixe o código em branco.":"O código inclui o endereço, token e certificado da instância.";
        var info=new Label(){Text=setupHint,Location=new Point(26,170),Size=new Size(468,40)};
        var detail=new Label(){Text="O certificado é validado apenas para este agente. Não altera o Windows.",Location=new Point(26,218),Size=new Size(468,44)};
        var progress=new ProgressBar(){Location=new Point(26,130),Size=new Size(468,18),Style=ProgressBarStyle.Marquee,MarqueeAnimationSpeed=25,Visible=false};
        var install=new Button(){Text="Instalar",Location=new Point(374,312),Size=new Size(120,34)};
        var cancel=new Button(){Text="Cancelar",Location=new Point(244,312),Size=new Size(120,34)};
        var state=new Label(){Location=new Point(26,108),Size=new Size(468,48),Font=new Font("Segoe UI",12,FontStyle.Bold),Visible=false};
        var diagnostic=new Label(){Location=new Point(26,160),Size=new Size(468,110),Visible=false};
        var next=new Label(){Location=new Point(26,270),Size=new Size(468,38),ForeColor=Color.DimGray,Visible=false};
        var fix=new Button(){Text="Corrigir dados",Location=new Point(244,312),Size=new Size(120,34),Visible=false};
        var close=new Button(){Text="Fechar",Location=new Point(374,312),Size=new Size(120,34),Visible=false};
        bool busy=false;
        // Keep the form open until the background installer has reached a result.
        form.FormClosing+=(a,b)=>{if(busy)b.Cancel=true;};
        cancel.Click+=(a,b)=>form.Close();
        close.Click+=(a,b)=>form.Close();
        Action showSetup=()=>{
            title.Text="Instalar agente de inventário";
            subtitle.Text="Envia inventário a cada 15 minutos. Não executa comandos remotos.";
            codeLabel.Visible=code.Visible=info.Visible=detail.Visible=install.Visible=cancel.Visible=true;
            progress.Visible=state.Visible=diagnostic.Visible=next.Visible=fix.Visible=close.Visible=false;
            info.ForeColor=Color.DimGray;info.Text=File.Exists(Config)?"Para atualizar o agente existente, deixe o código em branco.":"O código inclui o endereço, token e certificado da instância.";
            form.AcceptButton=install;form.CancelButton=cancel;code.Focus();
        };
        fix.Click+=(a,b)=>showSetup();
        install.Click+=(a,b)=>{
            string[] data;
            try {
                if(code.Text.Trim()=="" && File.Exists(Config)) {
                    data=Encoding.UTF8.GetString(ProtectedData.Unprotect(File.ReadAllBytes(Config),null,DataProtectionScope.LocalMachine)).Split('\n');
                    if(data.Length==2) data=new[]{data[0],data[1],""};
                    if(data.Length!=3 || !Valid(data[0],data[1])) throw new ArgumentException();
                } else data=DecodeCode(code.Text.Trim());
            } catch {
                info.Text="Código inválido. Copie novamente o código completo apresentado no painel.";
                info.ForeColor=Color.Firebrick;code.Focus();return;
            }
            // A valid code is not proof of server acceptance; that comes from the report.
            busy=true;form.UseWaitCursor=true;form.ControlBox=false;
            code.Clear();codeLabel.Visible=code.Visible=detail.Visible=install.Visible=cancel.Visible=false;
            form.AcceptButton=null;form.CancelButton=null;
            title.Text="Instalando o agente";
            subtitle.Text="Código reconhecido. Aguarde a configuração e o primeiro envio.";
            info.ForeColor=Color.DimGray;info.Text="A coleta inicial pode levar até alguns minutos.";
            progress.Visible=true;
            var worker=new BackgroundWorker();
            worker.DoWork+=(sender,eventArgs)=>{
                eventArgs.Result=installWork(data);
            };
            worker.RunWorkerCompleted+=(sender,eventArgs)=>{
                busy=false;form.UseWaitCursor=false;form.ControlBox=true;
                progress.Visible=info.Visible=false;
                state.Visible=diagnostic.Visible=next.Visible=close.Visible=true;
                if(eventArgs.Error!=null) {
                    title.Text="Instalação não concluída";
                    subtitle.Text="Não foi possível finalizar a configuração do agente.";
                    state.Text="Falha na instalação";state.ForeColor=Color.Firebrick;
                    diagnostic.Text="Verifique as permissões administrativas, a pasta de instalação e o Agendador de Tarefas.";
                    next.Text="Você pode corrigir os dados ou fechar esta janela.";
                    fix.Text="Tentar novamente";fix.Visible=true;
                } else {
                    var outcome=(object[])eventArgs.Result;
                    int status=(int)outcome[0];string message=(string)outcome[1];
                    title.Text=status==0?"Instalação concluída":"Agente instalado";
                    subtitle.Text=status==0?"O NexoIT confirmou o recebimento do primeiro inventário.":"A configuração foi salva, mas o envio inicial não foi confirmado.";
                    state.Text=status==0?"Código aceito • Inventário recebido":"Primeiro envio pendente";
                    state.ForeColor=status==0?Color.FromArgb(22,120,70):Color.DarkGoldenrod;
                    diagnostic.Text=status==0?"O agente está configurado e continuará enviando inventário automaticamente a cada 15 minutos.":"Diagnóstico: "+message+"\nO agente tentará enviar novamente a cada 15 minutos.";
                    next.Text=status==0?"Você já pode fechar esta janela. Não é necessário instalar novamente.":"Você pode fechar a janela e verificar o último envio no painel.";
                    fix.Text="Corrigir dados";fix.Visible=status!=0;
                }
                form.AcceptButton=close;form.CancelButton=close;close.Focus();
                worker.Dispose();
            };
            worker.RunWorkerAsync();
        };
        form.Controls.AddRange(new Control[]{title,subtitle,codeLabel,code,info,detail,progress,install,cancel,state,diagnostic,next,fix,close});form.AcceptButton=install;form.CancelButton=cancel;
        return form;
    }
}
