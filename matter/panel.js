import {readFileSync,writeFileSync,renameSync,rmSync} from 'node:fs';
import {randomUUID} from 'node:crypto';
import {setTimeout as wait} from 'node:timers/promises';

export function panel({dir='/var/lib/steveos-ssmp', status='/run/steve-display-control/status.json',
  dpms='/sys/class/drm/card0-HDMI-A-1/dpms',
  boot=readFileSync('/proc/sys/kernel/random/boot_id','utf8').trim()}={}) {
  function read() {
    const s=JSON.parse(readFileSync(status));
    const age=Math.floor(Date.now()/1000)-s.updatedAt;
    // Auto mode with no active schedule leaves HDMI unchanged.
    if(s.screenAwake===null && s.mode==='auto'){
      const current=readFileSync(dpms,'utf8').trim();
      if(current==='On' || current==='Off') s.screenAwake=current==='On';
    }
    if(!Number.isInteger(s.updatedAt) || age<0 || age>150 || s.bootId!==boot || s.capabilityVersion!==2 || !s.applied || s.error ||
       s.localRecoveryActive || typeof s.screenAwake!=='boolean') throw Error('Panel not ready');
    return s;
  }
  async function command(on) {
    if(typeof on!=='boolean') throw Error('Invalid power');
    const current=read();
    if(current.screenAwake===on) return;
    const schedule=JSON.parse(readFileSync(dir+'/display_schedule.json'));
    if(schedule.timezone!==current.timezone || typeof schedule.enabled!=='boolean') throw Error('Schedule not ready');
    if(schedule.timezone==='America/Chicago') delete schedule.timezone;
    const requestId=randomUUID();
    const file=dir+'/display_control.json', tmp=file+'.'+requestId;
    const request={version:1,requestId,mode:on?'awake':'asleep',issuedAt:Math.floor(Date.now()/1000),bootId:boot,schedule};
    writeFileSync(tmp,JSON.stringify(request),{flag:'wx',mode:0o600,flush:true});
    try {renameSync(tmp,file)} finally {rmSync(tmp,{force:true})}
    for(let i=0;i<30;i++){
      await wait(100);
      const after=read();
      if(after.requestId===requestId && after.screenAwake===on) return;
    }
    throw Error('No confirmation from panel');
  }
  return {read,command};
}
