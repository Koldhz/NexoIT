using System;
using System.Linq;
using System.IO;
using System.Reflection;
using System.Text;
using System.Windows.Forms;
using System.Drawing;

// Tests completion states with fake results. Never invokes the real installer.
class InstallerUiTest {
    static int failures=0;
    static void Check(bool condition,string message) {
        if(!condition){Console.WriteLine("FAIL: "+message);failures++;}
    }
    [STAThread] static int Main(string[] args) {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        var build=Assembly.LoadFrom(args[0]).GetType("Agent").GetMethod("BuildInstallerForm",BindingFlags.Static|BindingFlags.NonPublic);
        string json="{\"url\":\"https://example.invalid\",\"token\":\""+new string('A',43)+"\",\"ca\":\"\"}";
        string code="NEXO1."+Convert.ToBase64String(Encoding.UTF8.GetBytes(json));
        for(int scenario=0;scenario<3;scenario++) {
            int test=scenario,calls=0;
            Func<string[],object[]> fake=(data)=>{
                calls++;
                if(test==2) throw new InvalidOperationException("simulated");
                return new object[]{test,test==0?"confirmed":"HTTP 401: token inválido"};
            };
            using(var form=(Form)build.Invoke(null,new object[]{fake}))
            using(var timer=new Timer()) {
                form.ShowInTaskbar=false;form.Opacity=0;form.StartPosition=FormStartPosition.Manual;form.Location=new Point(-32000,-32000);
                var input=form.Controls.OfType<TextBox>().Single();
                var install=form.Controls.OfType<Button>().Single(b=>b.Text=="Instalar");
                var close=form.Controls.OfType<Button>().Single(b=>b.Text=="Fechar");
                int ticks=0;
                form.Shown+=(s,e)=>{
                    input.Text=code;
                    install.PerformClick();
                    timer.Start();
                };
                timer.Interval=50;
                timer.Tick+=(s,e)=>{
                    if(++ticks>100){timer.Stop();Check(false,"completion timeout");Application.ExitThread();return;}
                    if(!close.Visible)return;
                    timer.Stop();
                    Check(!install.Visible && !input.Visible,"setup hidden after completion");
                    Check(input.Text=="","secret cleared");
                    Check(form.AcceptButton==close,"Enter closes instead of reinstalling");
                    Check(calls==1,"one install call");
                    string text=String.Join(" ",form.Controls.OfType<Label>().Where(l=>l.Visible).Select(l=>l.Text));
                    Check(text.Contains(test==0?"Código aceito":test==1?"Primeiro envio pendente":"Falha na instalação"),"expected completion state "+test);
                    Check(form.Controls.OfType<Button>().Any(b=>b.Visible&&(b.Text=="Corrigir dados"||b.Text=="Tentar novamente"))==(test!=0),"retry only on error");
                    close.PerformClick();
                };
                Application.Run(form);
                Check(form.IsDisposed,"Fechar closes form");
                Console.WriteLine("Scenario "+test+" finished");
            }
        }
        return failures==0?0:1;
    }
}
