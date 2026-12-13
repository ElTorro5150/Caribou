// Local read-only aggregate. No credentials, device enrollment or network writes.
function esc(value) {
  return String(value == null ? "Unavailable" : value).replace(/[&<>"']/g,
    c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&apos;"}[c]));
}
function line(value, limit=36) {
  const text=String(value == null ? "Unavailable" : value);
  return text.length>limit ? text.slice(0,limit-3)+"..." : text;
}
export function get(app, context) {
  let d=null;
  try { d=frameos.fetchJson("http://127.0.0.1:5151/internal/frame-status"); } catch (_) {}
  const W=1024,H=600;
  let s='<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="600" viewBox="0 0 1024 600">'+
    '<rect width="1024" height="600" fill="#0b1020"/>'+
    '<rect x="32" y="22" width="86" height="50" rx="14" fill="#111c35" stroke="#ff850a" stroke-width="3"/>';
  function text(x,y,size,value,color="#f8fafc",weight="400") {
    return '<text x="'+x+'" y="'+y+'" font-family="sans-serif" font-size="'+size+'" font-weight="'+weight+'" fill="'+color+'">'+esc(value)+'</text>';
  }
  s+=text(46,57,26,"5150","#f8fafc","700")+text(140,59,34,"Steve Status","#f8fafc","700");
  s+=text(32,96,17,d ? "Read-only health information - refreshes every 15 seconds" : "Status unavailable - Refresh to try again",d?"#cbd5e1":"#fda4af");
  function card(x,y,title,values) {
    s+='<rect x="'+x+'" y="'+y+'" width="468" height="112" rx="14" fill="#17223b"/>';
    s+=text(x+18,y+28,17,title,"#a8b8d5","700");
    values.slice(0,3).forEach((v,i)=>{s+=text(x+18,y+55+i*23,21,line(v));});
  }
  const addresses=d&&d.network&&Array.isArray(d.network.addresses)?d.network.addresses:[];
  const network=addresses.slice(0,2).map(a=>(a.label||(a.interface==="eth0"?"Ethernet":a.interface==="wlan0"?"Wi-Fi":"Network"))+": "+a.address);
  card(32,112,"NETWORK",network.length?network:["No address available"]);
  const state=v=>v==="running"?"Running":v==="stopped"?"Stopped":"Unavailable";
  card(524,112,"SERVICES",["Slideshow engine: "+state(d&&d.slideshow),"Photo uploader: "+state(d&&d.uploader)]);
  const bytes=d&&d.freeBytes;
  card(32,244,"PHOTOS AND STORAGE",[d&&Number.isInteger(d.photos)?d.photos+" photos":"Photo count unavailable",
    typeof bytes==="number"&&Number.isFinite(bytes)?(bytes/1073741824).toFixed(1)+" GiB free":"Free space unavailable", "Tap for drive charts"]);
  const b=d&&d.backups;
  card(524,244,"BACKUPS",b?[b.label,b.configured?"Last: "+b.last:"Connect and set up backup storage",b.configured?b.timezone:""]:["Unavailable"]);
  const build=d&&d.build;
  card(32,376,"SOFTWARE",["Build: "+(build&&build.source||"Unavailable"),"Runtime: "+(build&&build.runtime||"Unavailable")]);
  const up=d&&d.uptimeSeconds;
  card(524,376,"UPTIME",typeof up==="number"&&Number.isFinite(up)?[
    Math.floor(up/86400)+" days, "+Math.floor(up%86400/3600)+" hours",Math.floor(up%3600/60)+" minutes since startup"]:["Unavailable"]);
  for (const [x,label] of [[32,"Back to menu"],[360,"Refresh"],[688,"Slideshow"]]) {
    s+='<rect x="'+x+'" y="520" width="304" height="58" rx="14" fill="#29476d"/>';
    s+=text(x+26,557,25,label,"#f8fafc","700");
  }
  s+='</svg>';
  frameos.setNextSleep(15);
  return frameos.svg(s,{width:W,height:H});
}
