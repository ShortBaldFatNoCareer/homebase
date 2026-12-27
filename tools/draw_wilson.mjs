// Redraws every picture of Wilson. Run: npm i sharp && node tools/draw_wilson.mjs
import {createRequire} from 'module'; const require=createRequire(import.meta.url); const sharp=require('sharp');
import {BANDANAS,ball,heart,loaf,nap,pf,print,run,sitting,st} from './wilson.mjs';
import {at,box,cloud,dots,fade,frame,glow,lamp,moon,oval,plant,sofa,spark,window} from './props.mjs';
const out=new URL('../homebase/assets/wilson/', import.meta.url).pathname;
const BG={sleepy:['#4b5a9a','#7381bd'],content:['#7fc4b8','#a8ddcf'],happy:['#ffb765','#ffd89a'],zoomies:['#ff8b98','#ffbdb0']};
function scene(m,o){const [a,b]=BG[m];let s='';
 if(m==='sleepy'){
  s=`<g fill="#fff">${[[90,90,4],[190,170,3],[470,60,4],[720,220,3],[560,140,3],[60,300,3]].map(([x,y,r])=>`<circle cx="${x}" cy="${y}" r="${r}" opacity=".85"/>`).join('')}</g><path d="M690,66 a52,52 0 1 0 34,86 a44,44 0 1 1 -34,-86Z" fill="#ffe9a8"/>`
  +`<ellipse cx="410" cy="614" rx="350" ry="82" fill="#5c8f7d"/><ellipse cx="410" cy="590" rx="318" ry="62" fill="#a9d3bf"/>`;
  s+=nap(m,o)
  +`<g fill="#fff" font-family="DejaVu Sans" font-weight="700"><text x="500" y="318" font-size="44">z</text><text x="540" y="274" font-size="58" opacity=".9">z</text><text x="590" y="218" font-size="72" opacity=".8">z</text></g>`;
 } else {
  const hill={content:'#5fab96',happy:'#8cc36c',zoomies:'#f2607a'}[m];
  if(m==='happy') s+=`<circle cx="690" cy="104" r="58" fill="#fff3c4"/>`;
  if(m==='zoomies') s+=`<g stroke="#fff" stroke-width="10" stroke-linecap="round" opacity=".9"><path d="M36,330 h84 M22,400 h110 M50,470 h74 M690,330 h84 M676,400 h104 M690,470 h70"/></g>`;
  s+=`<path d="M0,610 Q220,565 420,602 T800,590 V720 H0Z" fill="${hill}"/><ellipse cx="400" cy="${m==='zoomies'?690:684}" rx="${m==='zoomies'?165:220}" ry="22" fill="#000" opacity=".15"/>`;
  const dog=sitting(m,o,{content:8,happy:-6,zoomies:-20}[m]);
  s+=m==='zoomies'?`<g transform="translate(56,40) scale(.86) rotate(-5 400 400)">${dog}</g>`:`<g transform="translate(48,72) scale(.88)">${dog}</g>`;
  if(m==='happy') s+=ball(142,640,36)+`<g fill="#ef6f8e">${[[120,180,1],[176,110,.65],[700,300,.8]].map(([x,y,k])=>`<path transform="translate(${x},${y}) scale(${k})" d="M0,26 C-46,-8 -24,-40 0,-16 C24,-40 46,-8 0,26Z"/>`).join('')}</g>`;
  if(m==='content') s+=ball(664,656,32);
  if(m==='zoomies') s+=ball(664,196,36)+`<g fill="#fff3c4">${[[110,150],[96,580],[716,570]].map(([x,y])=>`<path transform="translate(${x},${y})" d="M0,-24 L7,-7 L24,0 L7,7 L0,24 L-7,7 L-24,0 L-7,-7Z"/>`).join('')}</g><path d="M700,230 q30,30 26,70" fill="none" stroke="#fff" stroke-width="7" stroke-linecap="round" stroke-dasharray="4 16"/>`;
 }
 return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 720" width="800" height="720"><defs><linearGradient id="g" x2="0" y2="1"><stop stop-color="${a}"/><stop offset="1" stop-color="${b}"/></linearGradient></defs><rect width="800" height="720" fill="url(#g)"/>${s}</svg>`;}
const moods=['sleepy','content','happy','zoomies'],fits=['plain',...Object.keys(BANDANAS).filter(o=>o!=='paws'),'bowtie','sweater','party','shades','crown','flowers','beanie','cowboy','wizard','pirate'];
const all=moods.flatMap(m=>fits.map(f=>[m,f]));
await Promise.all(all.map(([m,f])=>sharp(Buffer.from(scene(m,f))).png({palette:true,quality:100,effort:10}).toFile(`${out}${m}_${f}.png`)));
await sharp(Buffer.from(scene('happy','bandana')),{density:144}).extract({left:220,top:120,width:1160,height:1160}).resize(1024).png({palette:true}).toFile(new URL('../docs/wilson_avatar.png', import.meta.url).pathname);

// ---- the wide pictures of him at home, for the top of the dashboard
const HOME={ // wall, floor, sofa [cloth, line, cushion], rug, window
 sleepy:{wall:['#46508c','#5d69a8'],trim:'#7683bf',floor:['#4d4470','#413a61'],plank:'#5c5283',sofa:['#6f62ac','#4a4080','#8174c0'],rug:['#5c8f7d','#a9d3bf'],frame:'#c9d1f2',line:'#8a95cc'},
 content:{wall:['#a5dacd','#c3e8de'],trim:'#eefaf5',floor:['#d9a878','#c98f5f'],plank:'#b97f50',sofa:['#ee9a78','#b5603f','#f6b397'],rug:['#5fab96','#8accb9'],frame:'#fff',line:'#b9cfc6'},
 happy:{wall:['#ffcf8c','#ffe0ae'],trim:'#fff6e2',floor:['#d99a62','#c98650'],plank:'#b67440',sofa:['#5fb0ad','#33787a','#82c8c4'],rug:['#e77c8e','#f7b1b8'],frame:'#fff',line:'#dcc7a0'},
 zoomies:{wall:['#ff9dab','#ffc3c0'],trim:'#ffeceb',floor:['#c9845f','#b8714d'],plank:'#a5613f',sofa:['#8d7fd8','#5a4ba5','#a99df0'],rug:['#f2607a','#ff9aa8'],frame:'#fff',line:'#e5b9b6'},
};
function view(m){
 if(m==='sleepy') return box(-122,-102,244,204,'#232a57')+dots([[-90,-70,3],[-40,-84,2],[-70,-20,2],[90,-84,2.5],[30,60,2],[-100,50,3],[100,70,2]])+moon(48,-44,.72)+pf('M-122,102 V74 Q-40,44 40,74 T122,66 V102Z','#1b2146');
 const hill={content:['#8fd3e8','#7dbb74','#5f9f5c'],happy:['#8fd6f5','#9ad27a','#78b85c'],zoomies:['#a6dcf7','#a3d67e','#7fbf62']}[m];
 return box(-122,-102,244,204,hill[0])+(m==='content'?cloud(50,-54,.5)+cloud(-70,-30,.36):`<circle cx="70" cy="-56" r="27" fill="#ffe27a"/>`+cloud(-54,-50,.45))+pf('M-122,102 V46 Q-50,6 30,46 T122,36 V102Z',hill[1])+pf('M-122,102 V78 Q-20,52 122,80 V102Z',hill[2]);
}
function home(m){const h=HOME[m];
 return fade(...h.wall,f=>box(0,0,1200,350,f,'none',0))+box(0,322,1200,22,h.trim,'none',0)
 +fade(...h.floor,f=>box(0,344,1200,136,f,'none',0))+st('M0,378 H1200 M0,424 H1200 M180,344 V378 M520,344 V378 M930,344 V378 M60,378 V424 M330,378 V424 M860,378 V424 M1130,378 V424 M220,424 V480 M1010,424 V480',h.plank,3)
 +at(976,166,1.05,window(view(m),h.frame,h.line))
 +at(334,96,.82,frame(120,96,print(0,4,2.1).replaceAll('#fff',h.sofa[1])),-3)+at(196,84,.7,frame(92,112,heart('#ef6f8e')(0,4,1.5)),2)
 +(m==='sleepy'?glow(74,116,210,'#ffd98a',.55):'')+at(74,250,.86,lamp(m==='sleepy'))
 +at(286,276,.98,sofa(...h.sofa))+at(1150,322,.9,plant());}
function banner(m,o){const h=HOME[m];let s=home(m);
 const rug=(x,y,rx,ry)=>oval(x,y,rx,ry,h.rug[0])+oval(x,y-5,rx-26,ry-14,h.rug[1]);
 if(m==='sleepy') s+=rug(640,446,370,62)+at(280,-94,.85,nap(m,o))+`<g fill="#fff">${[[772,196,.62],[812,152,.84],[862,100,1.1]].map(([x,y,k])=>`<path transform="translate(${x},${y}) scale(${k})" d="M0,0 H34 V9 L15,31 H35 V42 H-2 V33 L18,11 H0Z"/>`).join('')}</g>`;
 if(m==='content') s+=rug(620,448,360,58)+at(324,-42,.74,loaf(m,o))+ball(900,436,28);
 if(m==='happy') s+=rug(620,462,380,58)+at(324,54,.74,sitting(m,o,-6))+ball(912,430,30)+[[770,70,.9],[814,116,.6],[446,76,.7]].map(([x,y,k])=>heart('#ef6f8e')(x,y,k*1.8)).join('');
 if(m==='zoomies') s+=rug(620,452,390,46)+oval(620,462,230,12,'#000').replace('/>',' opacity=".14"/>')+`<g stroke="#fff" stroke-width="9" stroke-linecap="round" opacity=".9"><path d="M936,150 h120 M960,230 h150 M930,330 h96 M985,392 h120"/></g>`+at(338,30,.67,run(m,o),-3)+ball(222,372,28)+st('M252,346 q26,-30 58,-34','#fff',6).replace('/>',' stroke-dasharray="3 15"/>')+spark(800,66,1)+spark(744,30,.6);
 return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 480" width="1200" height="480">${s}</svg>`;}
await Promise.all(all.map(([m,f])=>sharp(Buffer.from(banner(m,f))).png({palette:true,colours:128,dither:.6,effort:10}).toFile(`${out}banner_${m}_${f}.png`)));
