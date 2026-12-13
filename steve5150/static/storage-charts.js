/* Read-only drive charts. Use text nodes for every server-supplied label. */
(() => {
  'use strict';
  const ns = 'http://www.w3.org/2000/svg';
  const bytes = n => (n / 1073741824).toFixed(1) + ' GiB';
  window.renderSteveStorage = (container, inventory) => {
    container.replaceChildren();
    if (!inventory || !inventory.available) {
      container.textContent = 'Storage information unavailable';
      return;
    }
    for (const drive of (inventory.drives || []).slice(0, 65)) {
      const card = document.createElement('section');
      card.className = 'driveCard';
      const heading = document.createElement('h3');
      heading.textContent = drive.label;
      card.append(heading);
      const totals = [drive.totalBytes, drive.usedBytes, drive.freeBytes];
      const valid = drive.state === 'mounted' && totals.every(v => typeof v === 'number' && Number.isFinite(v) && v >= 0)
        && drive.totalBytes > 0 && drive.usedBytes + drive.freeBytes === drive.totalBytes;
      const text = document.createElement('p');
      if (valid) {
        const used = drive.usedBytes / drive.totalBytes * 100;
        const description = `Used ${bytes(drive.usedBytes)} (${used.toFixed(1)}%); Free ${bytes(drive.freeBytes)} (${(100-used).toFixed(1)}%); Total ${bytes(drive.totalBytes)}`;
        const svg = document.createElementNS(ns, 'svg');
        svg.setAttribute('viewBox', '0 0 120 120');
        svg.setAttribute('role', 'img');
        svg.setAttribute('aria-label', description);
        const circle = document.createElementNS(ns, 'circle');
        for (const [k,v] of Object.entries({cx:60,cy:60,r:60,fill:'#334155'})) circle.setAttribute(k,v);
        svg.append(circle);
        if (used >= 100) {
          const full = document.createElementNS(ns,'circle');
          for (const [k,v] of Object.entries({cx:60,cy:60,r:60,fill:'#f97316'})) full.setAttribute(k,v);
          svg.append(full);
        } else if (used > 0) {
          const angle = 2*Math.PI*used/100, endX=60+60*Math.sin(angle), endY=60-60*Math.cos(angle);
          const slice = document.createElementNS(ns,'path');
          slice.setAttribute('d',`M 60 60 L 60 0 A 60 60 0 ${used>50?1:0} 1 ${endX} ${endY} Z`);
          slice.setAttribute('fill','#f97316');svg.append(slice);
        }
        card.append(svg);
        text.textContent = description;
        if (typeof drive.availableBytes === 'number' && drive.availableBytes < drive.freeBytes)
          text.textContent += `. Available to apps: ${bytes(drive.availableBytes)}; remaining free space is reserved.`;
      } else {
        text.textContent = ({unmounted:'Connected, not mounted — usage unavailable',disconnected:'Not connected',unavailable:'Usage unavailable'})[drive.state] || 'Usage unavailable';
      }
      card.append(text);
      container.append(card);
    }
  };
})();
