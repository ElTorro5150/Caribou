const WEATHER_URL = "http://127.0.0.1:5151/internal/weather"

function esc(value) {
  return String(value == null ? "" : value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
}

function cloud(x, y, color) {
  return '<circle cx="' + (x+25) + '" cy="' + (y+30) + '" r="15" fill="' + color + '"/>' +
    '<circle cx="' + (x+43) + '" cy="' + (y+23) + '" r="20" fill="' + color + '"/>' +
    '<circle cx="' + (x+62) + '" cy="' + (y+31) + '" r="14" fill="' + color + '"/>' +
    '<rect x="' + (x+24) + '" y="' + (y+30) + '" width="40" height="16" rx="8" fill="' + color + '"/>'
}

function moon(x,y,phase,southern) {
  const cx=x+43,cy=y+34,r=17
  const cycle=Number.isFinite(phase)?phase:0.125
  const terminator=Math.cos(2*Math.PI*cycle)
  const waxing=(cycle<0.5)!==Boolean(southern)
  const edge=waxing?1:0
  const inward=terminator>=0?1-edge:edge
  const width=Math.abs(terminator)*r
  const disk='<circle cx="'+cx+'" cy="'+cy+'" r="'+r+'" fill="#334155" stroke="#94a3b8"/>'
  return disk+'<path d="M '+cx+' '+(cy-r)+' A '+r+' '+r+' 0 0 '+edge+' '+cx+' '+(cy+r)+
    ' A '+width+' '+r+' 0 0 '+inward+' '+cx+' '+(cy-r)+' Z" fill="#dbeafe"/>'
}
function icon(kind, x, y, daylight, phase, southern) {
  const k=String(kind||"unknown")
  if (!daylight && k==="clear") return moon(x,y,phase,southern)
  if (!daylight && k==="partly-cloudy") return moon(x-10,y-8,phase,southern)+cloud(x+8,y+8,"#dbeafe")
  if (k==="clear") return '<circle cx="'+(x+44)+'" cy="'+(y+35)+'" r="18" fill="#fbbf24"/>'
  if (k==="partly-cloudy") return '<circle cx="'+(x+31)+'" cy="'+(y+24)+'" r="15" fill="#fbbf24"/>'+cloud(x+8,y+8,"#dbeafe")
  if (k==="cloudy") return cloud(x,y,"#dbeafe")
  if (k==="rain") return cloud(x,y,"#dbeafe")+
    '<rect x="'+(x+28)+'" y="'+(y+51)+'" width="5" height="15" rx="2" fill="#60a5fa"/>'+
    '<rect x="'+(x+44)+'" y="'+(y+51)+'" width="5" height="15" rx="2" fill="#60a5fa"/>'+
    '<rect x="'+(x+60)+'" y="'+(y+51)+'" width="5" height="15" rx="2" fill="#60a5fa"/>'
  if (k==="snow") return cloud(x,y,"#dbeafe")+
    '<circle cx="'+(x+31)+'" cy="'+(y+58)+'" r="3" fill="#ffffff"/>'+
    '<circle cx="'+(x+47)+'" cy="'+(y+62)+'" r="3" fill="#ffffff"/>'+
    '<circle cx="'+(x+62)+'" cy="'+(y+56)+'" r="3" fill="#ffffff"/>'
  if (k==="storm") return cloud(x,y,"#cbd5e1")+
    '<polygon points="'+(x+47)+','+(y+46)+' '+(x+36)+','+(y+66)+' '+(x+48)+','+(y+63)+' '+(x+41)+','+(y+79)+' '+(x+62)+','+(y+55)+' '+(x+50)+','+(y+58)+'" fill="#facc15"/>'
  if (k==="fog") return '<rect x="'+(x+18)+'" y="'+(y+23)+'" width="55" height="7" rx="3" fill="#dbeafe"/>'+
    '<rect x="'+(x+27)+'" y="'+(y+39)+'" width="50" height="7" rx="3" fill="#cbd5e1"/>'+
    '<rect x="'+(x+15)+'" y="'+(y+55)+'" width="53" height="7" rx="3" fill="#94a3b8"/>'
  if (k==="wind") return '<rect x="'+(x+15)+'" y="'+(y+23)+'" width="58" height="7" rx="3" fill="#dbeafe"/>'+
    '<rect x="'+(x+28)+'" y="'+(y+40)+'" width="48" height="7" rx="3" fill="#cbd5e1"/>'+
    '<rect x="'+(x+18)+'" y="'+(y+57)+'" width="42" height="7" rx="3" fill="#94a3b8"/>'
  return '<circle cx="'+(x+44)+'" cy="'+(y+38)+'" r="20" fill="#64748b"/>'
}

function analogFace(x, y, radius, hour, minute) {
  function point(turn, length) {
    const angle = turn * 2 * Math.PI
    return [x + Math.sin(angle) * length, y - Math.cos(angle) * length]
      .map(value => Math.round(value * 10) / 10)
  }
  function dot(cx, cy, r, color) {
    return `<circle cx="${cx}" cy="${cy}" r="${r}" fill="${color}"/>`
  }
  function hand(turn, length, width, color) {
    const points = [point(turn + 0.25, width), point(turn, length), point(turn - 0.25, width)]
    return `<polygon points="${points.map(pair => pair.join(",")).join(" ")}" fill="${color}"/>`
  }
  let face = `<circle cx="${x}" cy="${y}" r="${radius}" fill="#111d33" stroke="#94a3b8" stroke-width="1.5"/>`
  for (let marker = 0; marker < 12; marker++) {
    const [cx, cy] = point(marker / 12, radius * 0.80)
    const quarter = marker % 3 === 0
    face += dot(cx, cy, quarter ? 2.5 : 1.4, quarter ? "#f8fafc" : "#94a3b8")
  }
  return face + hand((hour % 12 + minute / 60) / 12, radius * 0.53, 3.5, "#f8fafc") +
    hand(minute / 60, radius * 0.71, 2.5, "#7dd3fc") + dot(x, y, 3.5, "#f8fafc")
}

// Paint on a normal photo/clock update. A separate slideshow wake would
// enumerate the library and reload the current image just to redraw a badge.
function updateBadge(app, rect, text, occupied) {
  // This memory-only field exists only on frames with a local update panel.
  const cached=app.state.updateDecision
  if (!cached) return ""
  const now=Date.now()
  let decision=cached
  if (!(cached.until>now && cached.until<=now+60000)) {
    decision={until:now+60000,attention:false}
    try {
      const response=frameos.httpRequest("http://127.0.0.1:8788/updates-status",{
        method:"GET",headers:{"X-SteveOS-Action":"updates-status"},timeoutMs:600
      })
      if (response.status===200) {
        const result=JSON.parse(response.body)
        decision.attention=result.attention===true
        decision.restart=result.rebootRequired===true
      }
    } catch (_) { /* The slideshow remains usable while services start. */ }
    frameos.setState("updateDecision",decision)
  }
  const box=decision.attention===true ? ["lower-right","lower-left","upper-left","upper-right"]
    .map(c=>rect(c,352,82)).find(b=>!occupied.some(o=>o && b.x<o.x+o.width+10 && b.x+b.width+10>o.x &&
      b.y<o.y+o.height+10 && b.y+b.height+10>o.y)) : null
  frameos.setState("updateBounds",box || null)
  if (!box) return ""
  occupied.push(box)
  const {x,y}=box
  return '<rect x="'+x+'" y="'+y+'" width="352" height="82" rx="18" fill="#101b30" stroke="#ffc271" stroke-width="3"/>'+
    '<path d="M'+(x+42)+' '+(y+15)+'l22 9v16q0 17 -22 27q-22 -10 -22 -27V'+(y+24)+'Z" fill="#ffc271"/>'+
    '<rect x="'+(x+40)+'" y="'+(y+28)+'" width="5" height="16" rx="2" fill="#101b30"/>'+
    '<circle cx="'+(x+42)+'" cy="'+(y+51)+'" r="3" fill="#101b30"/>'+
    text(x+80,y+34,22,"Security & Updates","#ffffff","700")+
    text(x+80,y+62,19,decision.restart?"Restart required":"Review updates","#ffc271","600")+
    '<path d="M'+(x+315)+' '+(y+30)+'l11 11l-11 11" stroke="#ffc271" stroke-width="4" fill="none"/>'
}

function wifiBadge(signal, rect, panel, text, occupied) {
  if (signal?.mirror !== true) return ""
  const p=signal.percent
  const valid=signal.connected===true && Number.isInteger(p) && p>=0 && p<=100
  const label=signal.connected===false?"No Wi-Fi":!valid?"Wi-Fi —":"Wi-Fi"
  const width=!valid?108:signal.style==="bar"?173:signal.style==="percent"?143:131
  const overlaps=b=>occupied.some(o=>o && b.x<o.x+o.width+10 && b.x+b.width+10>o.x &&
    b.y<o.y+o.height+10 && b.y+b.height+10>o.y)
  const box=["upper-right","upper-left","lower-right","lower-left"]
    .map(c=>rect(c,width,46)).find(b=>!overlaps(b))
  if (!box) return ""
  const x=box.x+71, y=box.y, ink="#92dfc9", track="#526884"
  let out=panel(box)+text(box.x+14,y+30,18,label,valid?"#f8fafc":"#fbbf80","600")
  if (!valid) return out
  if (signal.style==="percent") return out+text(x,y+30,19,p+"%",ink,"700")
  if (signal.style==="bar") {
    out+='<rect x="'+x+'" y="'+(y+16)+'" width="88" height="14" rx="4" fill="'+track+'"/>'
    if (p>0) out+='<rect x="'+x+'" y="'+(y+16)+'" width="'+(88*p/100)+'" height="14" rx="4" fill="'+ink+'"/>'
  } else {
    for (let i=0;i<5;i++) {
      const h=6+5*i
      out+='<rect x="'+(x+10*i)+'" y="'+(y+36-h)+'" width="7" height="'+h+'" rx="2" fill="'+(p>i*20?ink:track)+'"/>'
    }
  }
  return out
}

export function get(app, context) {
  const W=Number(app.frame.width)||1024,H=Number(app.frame.height)||600,m=18
  let payload=null
  try {payload=frameos.fetchJson(WEATHER_URL)} catch (_) {}
  const clock=payload && payload.clock,weather=payload && payload.weather
  const showWeather=Boolean(payload && payload.enabled && weather && Number.isFinite(Number(weather.temperatureF)))
  const analog = clock?.style === "analog" && Number.isInteger(clock.hour) && clock.hour >= 0 && clock.hour < 24 &&
    Number.isInteger(clock.minute) && clock.minute >= 0 && clock.minute < 60
  const showClock=Boolean(clock && clock.enabled && (analog || clock.text))
  const combined=showWeather && showClock && clock.combined
  const corners=["upper-left","upper-right","lower-left","lower-right"]
  let seed=Number(app.state.weatherCornerSeed)||0
  if (!seed) {seed=1+Math.floor(Math.random()*2147483646);frameos.setState("weatherCornerSeed",seed)}
  function corner(value,salt) {
    if (value!=="random") return corners.includes(value)?value:"lower-right"
    let hash=seed+salt
    const filename=String(app.state.currentFilename||"")
    for (let i=0;i<filename.length;i++) hash=((hash*31)^filename.charCodeAt(i))>>>0
    return corners[hash%4]
  }
  const weatherCorner=corner(payload && payload.corner,0),clockCorner=combined?weatherCorner:corner(clock && clock.corner,17)
  frameos.setState("weatherEnabled",showWeather)
  frameos.setState("weatherCorner",weatherCorner)
  function rect(c,width,height) {return {x:c.endsWith("right")?W-m-width:m,y:c.startsWith("lower")?H-m-height:m,width,height}}
  function text(x,y,size,value,color="#ffffff",weight="400") {
    return '<text x="'+x+'" y="'+y+'" fill="'+color+'" font-size="'+size+'" font-family="sans-serif" font-weight="'+weight+'">'+esc(value)+'</text>'
  }
  function panel(b) {return '<rect x="'+b.x+'" y="'+b.y+'" width="'+b.width+'" height="'+b.height+'" rx="18" fill="#0f172a" fill-opacity="0.82"/>'}
  let svg='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 '+W+' '+H+'" width="'+W+'" height="'+H+'">'
  // Font advances calibrated to FrameOS rendered glyph widths; 15px outer margins.
  const glyphWidths={" ":0.3178,"!":0.4009,"\"":0.46,"#":0.838,"$":0.6362,"%":0.9502,"&":0.7798,"'":0.2748,"(":0.3902,")":0.3902,"*":0.5,"+":0.838,",":0.3178,"-":0.3608,".":0.3178,"/":0.3369,"0":0.6362,"1":0.6362,"2":0.6362,"3":0.6362,"4":0.6362,"5":0.6362,"6":0.6362,"7":0.6362,"8":0.6362,"9":0.6362,":":0.3369,";":0.3369,"<":0.838,"=":0.838,">":0.838,"?":0.5308,"@":1.0,"A":0.6841,"B":0.6861,"C":0.6983,"D":0.77,"E":0.6319,"F":0.5752,"G":0.7748,"H":0.752,"I":0.295,"J":0.295,"K":0.6558,"L":0.5572,"M":0.8628,"N":0.7481,"O":0.7872,"P":0.603,"Q":0.7872,"R":0.6948,"S":0.6348,"T":0.6108,"U":0.7319,"V":0.6841,"W":0.9888,"X":0.685,"Y":0.6108,"Z":0.685,"[":0.3902,"\\":0.3369,"]":0.3902,"^":0.838,"_":0.5,"`":0.5,"a":0.6128,"b":0.6348,"c":0.5498,"d":0.6348,"e":0.6153,"f":0.352,"g":0.6348,"h":0.6338,"i":0.2778,"j":0.2778,"k":0.5791,"l":0.2778,"m":0.9741,"n":0.6338,"o":0.6119,"p":0.6348,"q":0.6348,"r":0.4111,"s":0.5209,"t":0.392,"u":0.6338,"v":0.5919,"w":0.8178,"x":0.5919,"y":0.5919,"z":0.5248,"{":0.6362,"|":0.3369,"}":0.6362,"~":0.838}
  function textWidth(value,size) {return Array.from(String(value||"" )).reduce((sum,c)=>sum+(glyphWidths[c]||0.65)*size*0.89,0)}
  const description=String(weather&&weather.description||"Current conditions").slice(0,23)
  // Reserve actual label width plus a visible gutter before the clock column.
  // The extra allowance covers glyph overhang and font fallback on the frame.
  const clockOffset=Math.max(analog ? 310 : 205,90+Math.ceil(textWidth(description,18)*1.12)+24)
  const dateWidth = textWidth(clock?.date, 14)
  const clockWidth = Math.ceil(Math.max(dateWidth, analog ? 98 : textWidth(clock?.text, 34)))
  const combinedWidth = clockOffset + clockWidth + 15
  let wb=null, clockBounds=null
  if (showWeather) {
    const labels=(payload.showLocation!==false?1:0)+(payload.showSource!==false && payload.sourceLabel?1:0)
    const height = Math.max(92 + labels * 21, combined && analog ? 125 : 0)
    wb=rect(weatherCorner,combined?combinedWidth:310,height)
    svg+=panel(wb)
    if (combined) clockBounds={x:wb.x+clockOffset-8,y:wb.y,width:wb.width-clockOffset+8,height:wb.height}
    let top=wb.y
    if (combined && analog) {
      const left = wb.x + clockOffset
      svg += analogFace(left + clockWidth / 2, top + 53, 41, clock.hour, clock.minute)
      if (clock.date) svg += text(left + (clockWidth - dateWidth) / 2, top + 112, 14, clock.date, "#e2e8f0")
    } else if (combined) {
      svg+=text(wb.x+clockOffset,top+30,14,clock.date||"","#e2e8f0")
      svg+=text(wb.x+clockOffset,top+69,34,clock.text,"#ffffff","700")
    }
    const temp=payload.units==="celsius"?(Number(weather.temperatureF)-32)*5/9:Number(weather.temperatureF)
    svg+=icon(String(weather.condition||"unknown"),wb.x+4,top+6,payload.isDay!==false,payload.moonPhase,payload.southernHemisphere)
    svg+=text(wb.x+90,top+43,34,String(Math.round(temp))+(payload.units==="celsius"?"\u00b0C":"\u00b0F"),"#ffffff","700")
    svg+=text(wb.x+90,top+69,18,description,"#e2e8f0")
    let line=top+98
    if (payload.showLocation!==false) {svg+=text(wb.x+15,line,14,String(payload.location||weather.location||"").slice(0,37),"#e2e8f0");line+=21}
    if (payload.showSource!==false && payload.sourceLabel) svg+=text(wb.x+15,line,12,String(payload.sourceLabel).slice(0,43),"#cbd5e1")
  }
  frameos.setState("weatherBounds",wb)
  frameos.setState("weatherHitBounds",combined?{...wb,width:clockBounds.x-wb.x}:wb)
  if (showClock && !combined) {
    const cb=rect(clockCorner,analog ? 120 : 210,analog ? 120 : 68)
    if (wb && clockCorner===weatherCorner) cb.y=clockCorner.startsWith("lower")?wb.y-cb.height-10:wb.y+wb.height+10
    clockBounds=cb
    svg += panel(cb)
    svg += analog ? analogFace(cb.x + 60, cb.y + 60, 47, clock.hour, clock.minute) :
      text(cb.x+16,cb.y+45,34,clock.text,"#ffffff","700")
  }
  frameos.setState("clockBounds",clockBounds)
  const occupied=[wb,clockBounds]
  svg+=updateBadge(app,rect,text,occupied)
  svg+=wifiBadge(payload?.wifiStrength,rect,panel,text,occupied)
  if (showClock) {
    const photoRemaining=Math.max(0.2,((Number(app.state.photoDueAt)||Date.now()+300000)-Date.now())/1000)
    frameos.setNextSleep(Math.max(0.2,Math.min(photoRemaining,Number(clock.nextTickSeconds)||60)))
  }
  return frameos.svg(svg+'</svg>',{width:W,height:H})
}
