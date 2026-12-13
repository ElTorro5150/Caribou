export function get(app, context) {
  let panel,data;
  try { data=frameos.fetchJson('http://127.0.0.1:5151/internal/frame-status');panel=data.backupPanel; } catch (_) { panel=null; }
  const esc=v=>String(v==null?'':v).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&apos;'}[c]));
  const text=(x,y,size,value,color='#f8fafc')=>`<text x="${x}" y="${y}" font-family="sans-serif" font-size="${size}" fill="${color}">${esc(value)}</text>`;
  let svg='<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="600"><rect width="1024" height="600" fill="#0b1020"/>';
  svg+='<rect x="32" y="22" width="86" height="50" rx="14" fill="#111c35" stroke="#ff850a" stroke-width="3"/>';
  svg+=text(46,57,26,'5150')+text(140,60,34,'Backup & Restore');
  const available=panel&&panel.available;
  const busy=available&&['working','checking'].includes(panel.state);
  const preview=available&&panel.state==='preview'&&panel.preview;
  const lowSpace=data&&typeof data.freeBytes==='number'&&data.freeBytes<104857600;
  const ready=available&&panel.enrolled&&!lowSpace&&['ready','preview'].includes(panel.state);
  svg+=text(32,101,18,'Private backups on your enrolled external drive. Keep it connected while working.','#cbd5e1');
  svg+='<rect x="32" y="126" width="960" height="226" rx="16" fill="#17223b"/>';
  const message=lowSpace?'Low internal storage. Leave photos in place and use a maintenance backup.':available?panel.message:'Checking backup status. The uploader may pause briefly during backup.';
  const words=String(message).split(' ');let lines=[''];
  for(const word of words){if((lines[lines.length-1]+' '+word).length>69)lines.push(word);else lines[lines.length-1]+=(lines[lines.length-1]?' ':'')+word;}
  lines.slice(0,3).forEach((line,i)=>{svg+=text(54,164+i*26,22,line,busy?'#fdba74':'#f8fafc');});
  const record=preview||available&&panel.last;
  if(record){
    svg+=text(54,265,20,(preview?'Selected backup: ':'Last verified backup: ')+record.label);
    svg+=text(54,296,20,record.photoCount+' photos / preferences / certificates / enrolled devices');
  }else svg+=text(54,275,20,'No verified backup has been reported yet.','#cbd5e1');
  svg+=text(54,327,17,preview?'Confirm below to replace the current photos and preferences. Unlock SSMP again afterward.':'A failed or interrupted restore retains a recovery checkpoint.','#cbd5e1');
  for(const [x,label,color] of [[32,'Back Up Now',ready?'#b45309':'#334155'],[524,preview?'Confirm Restore':'Restore Backup',ready?(preview?'#991b1b':'#29476d'):'#334155']]){
    svg+=`<rect x="${x}" y="384" width="468" height="96" rx="14" fill="${color}"/>`+text(x+30,443,30,label);
  }
  for(const [x,label] of [[32,'Back to menu'],[360,preview?'Cancel Restore':'Refresh'],[688,'Slideshow']])
    svg+=`<rect x="${x}" y="520" width="304" height="58" rx="14" fill="#29476d"/>`+text(x+24,557,25,label);
  svg+='</svg>';frameos.setNextSleep(5);
  return frameos.svg(svg,{width:1024,height:600});
}
