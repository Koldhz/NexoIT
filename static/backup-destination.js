(function () {
  const form=document.querySelector('#backup-destination-form');
  if (!form) return;
  const provider=form.querySelector('#id_provider');
  const method=form.querySelector('#id_method');
  const hint=document.querySelector('#backup-destination-hint');
  const path=form.querySelector('#id_destination');
  const cloud = document.querySelector('#cloud-import-fields');
  const isCloud = () => ['gdrive', 'onedrive', 'dropbox'].includes(provider.value);
  function refresh() {
    if (cloud) { cloud.hidden = !isCloud(); cloud.querySelectorAll('input').forEach(field => { field.disabled = !isCloud(); }); }
    if (method.value==='network') {
      path.placeholder='\\\\servidor\\backups\\nexoit';
      hint.textContent='Rede: informe um compartilhamento UNC no Windows ou pasta SMB/NFS montada no Linux. A conta do serviço precisa de leitura, gravação e exclusão. Não informe senha no caminho.';
    } else if (method.value==='rclone') {
      path.placeholder='meu-remote:nexoit';
      hint.textContent='Nuvem: importe uma conta autorizada acima ou informe um remote do rclone já configurado no servidor. O NexoIT testa a gravação e a leitura.';
    } else {
      path.placeholder='D:\\Backups\\NexoIT';
      hint.textContent='Pasta: escolha um diretório existente e dedicado. Para OneDrive, Google Drive ou Dropbox, use a pasta sincronizada pelo cliente instalado; o NexoIT confirma apenas a cópia na pasta.';
    }
  }
  provider.addEventListener('change',()=>{
    method.value=provider.value==='network'?'network':(provider.value==='s3'||isCloud())?'rclone':'folder';
    refresh();
  });
  method.addEventListener('change',refresh);
  refresh();
})();
