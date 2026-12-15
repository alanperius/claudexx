// Run from any directory with Node.js, @napi-rs/canvas 0.1.100, FFmpeg,
// Space Grotesk Bold and DejaVu Sans Mono Bold. Pass the GIF output path.
const { createCanvas, Path2D } = require('@napi-rs/canvas')
const { spawn } = require('node:child_process')
const { once } = require('node:events')
const canvas = createCanvas(1280,600), ctx=canvas.getContext('2d')
const mint='#43e7be', orange='#ff8956', white='#f5f7fa', gray='#a8bacd'
const mono='DejaVu Sans Mono', brand='Space Grotesk'
function box(x,y,w,h,color,r=0){
  ctx.fillStyle=color
  ctx.beginPath()
  ctx.roundRect(x,y,w,h,r)
  ctx.fill()
}
function text(value,x,y,size,color=white,font=mono,align='left'){
  ctx.font='bold '+size+'px "'+font+'"'
  ctx.fillStyle=color
  ctx.textAlign=align
  ctx.fillText(value,x,y)
}
box(0,0,1280,600,'#09111c')
for(const [x,y,tint] of [[1280,600,'#123b39'],[0,0,'#302128']]){
  const gradient=ctx.createRadialGradient(x,y,0,x,y,678)
  gradient.addColorStop(0,tint)
  gradient.addColorStop(1,'#09111c00')
  box(0,0,1280,600,gradient)
}
for(let x=653;x<1280;x+=23)for(let y=8;y<600;y+=23)box(x,y,2,2,'#ffffff22')
ctx.save()
ctx.translate(40,38)
ctx.scale(.49,.49)
ctx.fillStyle=orange
ctx.fill(new Path2D('M4 5H38V17H24L47 40L37 50L16 29V39H4Z M54 67L64 57L100 93H80Z'))
ctx.fillStyle=mint
ctx.fill(new Path2D('M62 5H96V39H84V29L20 93H0L76 17H62Z'))
ctx.restore()
text('Claudexx',102,79,47,white,brand)
text('PUSH  /  Previously linked',1238,72,26,gray,mono,'right')
text('→',640,300,49,mint,'DejaVu Sans','center')
text('←',640,349,49,orange,'DejaVu Sans','center')
const bg=ctx.getImageData(0,0,1280,600)
function frame(i){
  ctx.putImageData(bg,0,0)
  function typed(value,start,length){
    if(i<start)return ''
    if(i>=start+length)return value
    return value.slice(0,Math.floor(value.length*(i-start)/length))+'▍'
  }
  for(const codex of [false,true]){
    const x=codex?692:36, active=codex===(i<77), color=codex?mint:orange
    box(x,131,552,345,active?color:'#354654',20)
    box(x+2,133,548,341,'#17222f',18)
    box(x+2,199,548,275,'#0e1621',[0,0,18,18])
    for(let n=0;n<3;n++)box(x+25+20*n,160,11,11,'#67798d',6)
    text(codex?'Codex':'Claude Code',x+108,174,26,color,brand)
    text(active?'ACTIVE':'OPEN',x+425,172,19,active?color:gray)
    function line(y,s,col=white){
      text(s,x+25,y,25,col)
      if(ctx.measureText(s).width>502)throw Error('Line too long: '+s)
    }
    if(codex){
      line(248,'› Use a 30-minute cache TTL.')
      line(300,'✓ Turn complete',gray)
      line(365,typed('$claudexx:to-claude',23,14),mint)
      if(i>=41)line(430,'✓ Ready for your next message',mint)
    }else{
      line(250,'Cache policy',gray)
      line(324,i<86?'›':typed('› What changed in Codex?',86,14))
      if(i>=122)line(405,'Use a 30-minute cache TTL.',mint)
    }
  }
  if(i>=67&&i<=77)box(682-10.4*(i-67),325,18,18,white,9)
  const caption=i<23?'Both tabs are open and linked':i<41?'Push the update from Codex':i<77?'The update is ready':i<122?'Ask directly in the original Claude tab':'Claude received the new cache policy'
  text(caption,640,553,36,white,brand,'center')
  box(0,595,1280*(i+1)/160,5,mint)
}
async function main(){
  const ff=spawn('ffmpeg',['-v','error','-n','-f','rawvideo','-pixel_format','rgba','-video_size','1280x600','-framerate','10','-i','-','-map_metadata','-1','-filter_complex','[0:v]split[a][b];[a]palettegen[p];[b][p]paletteuse=dither=none','-loop','0',process.argv[2]||'claudexx-demo-push.gif'],{stdio:['pipe','inherit','inherit']})
  const done=once(ff,'close')
  for(let i=0;i<160;i++){
    frame(i)
    if(!ff.stdin.write(canvas.data()))await once(ff.stdin,'drain')
  }
  ff.stdin.end()
  const [code]=await done
  if(code!==0)throw Error('FFmpeg failed')
}
main().catch(e=>{console.error(e);process.exitCode=1})
