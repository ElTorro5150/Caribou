export function get(context, inputs) {
  let data;
  try { data=frameos.fetchJson('http://127.0.0.1:5151/internal/frame-status'); } catch (_) { data=null; }
  const esc=v=>String(v==null?'':v).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&apos;'}[c]));
  const text=(x,y,size,value,color='#f8fafc')=>`<text x="${x}" y="${y}" font-family="sans-serif" font-size="${size}" fill="${color}">${esc(value)}</text>`;
  const inventory=data&&data.drives;
  const drives=inventory&&Array.isArray(inventory.drives)?inventory.drives:[];
  const pages=Math.max(1,Math.ceil(drives.length/4));
  const page=Math.abs(Math.floor(Number(context.state.storagePage)||0))%pages;
  const gb=n=>(n/1073741824).toFixed(1)+' GiB';
  let svg='<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="600"><rect width="1024" height="600" fill="#0b1020"/>';
  svg+='<rect x="32" y="22" width="86" height="50" rx="14" fill="#111c35" stroke="#ff850a" stroke-width="3"/>';
  svg+=text(46,57,26,'5150')+text(140,60,34,'Steve Storage')+text(32,96,17,`Used: orange / Free: blue-gray - Page ${page+1} of ${pages}`,'#cbd5e1');
  if (!inventory||!inventory.available) svg+=text(32,118,17,'Some storage information is unavailable','#fda4af');
  drives.slice(page*4,page*4+4).forEach((drive,index)=>{
    const x=32+(index%2)*492,y=130+Math.floor(index/2)*184;
    svg+=`<rect x="${x}" y="${y}" width="468" height="168" rx="14" fill="#17223b"/>`;
    svg+=text(x+16,y+27,21,drive.label);
    const valid=drive.state==='mounted'&&[drive.totalBytes,drive.usedBytes,drive.freeBytes].every(n=>typeof n==='number'&&Number.isFinite(n)&&n>=0)&&drive.totalBytes>0&&drive.usedBytes+drive.freeBytes===drive.totalBytes;
    if(valid){
      const percent=drive.usedBytes/drive.totalBytes*100;
      const cx=x+70,cy=y+98,r=46;
      svg+=`<circle cx="${cx}" cy="${cy}" r="${r}" fill="#334155"/>`;
      if(percent>=100)svg+=`<circle cx="${cx}" cy="${cy}" r="${r}" fill="#f97316"/>`;
      else if(percent>0){
        const angle=2*Math.PI*percent/100,ex=cx+r*Math.sin(angle),ey=cy-r*Math.cos(angle);
        svg+=`<path d="M ${cx} ${cy} L ${cx} ${cy-r} A ${r} ${r} 0 ${percent>50?1:0} 1 ${ex} ${ey} Z" fill="#f97316"/>`;
      }
      svg+=text(x+134,y+70,19,`Used ${gb(drive.usedBytes)} (${percent.toFixed(1)}%)`);
      svg+=text(x+134,y+99,19,`Free ${gb(drive.freeBytes)} (${(100-percent).toFixed(1)}%)`);
      svg+=text(x+134,y+128,19,`Total ${gb(drive.totalBytes)}`);
    }else{
      svg+=text(x+16,y+78,20,({unmounted:'Connected, not mounted',disconnected:'Not connected'})[drive.state]||'Usage unavailable');
      if(drive.state==='unmounted') svg+=text(x+16,y+110,18,'Usage unavailable until mounted','#cbd5e1');
    }
  });
  if(!drives.length)svg+=text(32,170,22,'Storage information unavailable');
  for(const [x,label] of [[32,'Back to Status'],[360,'Next drives'],[688,'Slideshow']]){
    svg+=`<rect x="${x}" y="520" width="304" height="58" rx="14" fill="#29476d"/>`+text(x+24,557,25,label);
  }
  svg+='</svg>';frameos.setNextSleep(15);
  return frameos.svg(svg,{width:1024,height:600});
}
