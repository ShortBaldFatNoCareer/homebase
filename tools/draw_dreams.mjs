// Redraws the postcards of the places Wilson dreams about. Run: npm i sharp && node tools/draw_dreams.mjs
import {createRequire} from 'module'; const require=createRequire(import.meta.url); const sharp=require('sharp'); import fs from 'fs';
import {ball,flower,heart,leaf,loaf,path,pf,run,sitting,st} from './wilson.mjs';
import {apple,at,box,butterfly,carrot,clip,cloud,crate,dots,fade,fire,glow,heap,moon,oval,pine,shell,spark,sunflower,tent,tree,umbrella} from './props.mjs';
const out=new URL('../homebase/assets/dreams/', import.meta.url).pathname;
const sky=(a,b)=>fade(a,b,f=>box(0,0,1200,750,f,'none',0));
const shade=(x,y,rx)=>`<ellipse cx="${x}" cy="${y}" rx="${rx}" ry="${rx/11}" fill="#000" opacity=".13"/>`;
const stand=(x,y,k,dog)=>shade(x,y,230*k)+at(x-400*k,y-684*k,k,dog); // feet at x,y
const STARS=[[90,90,4],[210,190,3],[330,70,3],[470,150,4],[600,60,3],[730,170,3],[880,80,4],[1010,200,3],[1110,90,4],[150,320,3],[1060,330,3],[400,260,2.5],[820,280,2.5]];
const many=(n,f)=>Array.from({length:n},(_,i)=>f(i)).join('');
const rope=x=>{const t=x%600/600,[a,b,c]=x<600?[60,130,70]:[70,10,60];return Math.round((1-t)**2*a+2*t*(1-t)*b+t*t*c);}; // height of the market's bunting line
const PLACES={
 beach:()=>sky('#6fd3e6','#c9f3ee')+`<circle cx="960" cy="140" r="66" fill="#fff0b0"/>`+cloud(300,150,1.3)+cloud(680,90,.8)
  +box(0,360,1200,200,'#2fb4c8','none',0)+st('M80,410 q24,-14 48,0 t48,0 M620,400 q24,-14 48,0 t48,0 M960,440 q24,-14 48,0 t48,0 M330,440 q20,-12 40,0 t40,0','#a9ecf0',7)
  +at(760,366,.8,path('M-70,16 H70 L46,44 H-50Z','#fff','#d8b27a',5)+st('M0,16 V-96','#b98a56',7)+path('M8,-92 L62,2 H8Z','#ff8f7f','#c65b4c',4)+path('M-8,-76 L-44,2 H-8Z','#fff6e6','#d8b27a',4))
  +pf('M0,520 Q300,462 620,512 T1200,486 V750 H0Z','#fff')+pf('M0,540 Q300,482 620,532 T1200,506 V750 H0Z','#ffe2a3')
  +at(960,470,1.25,umbrella())+at(210,628,1.15,path('M-86,50 V-10 H-60 V-34 H-40 V-10 H-22 V-58 H22 V-10 H40 V-34 H60 V-10 H86 V50Z','#f3c878','#c9964a',6)+path('M-16,50 V22 a16,16 0 0 1 32,0 V50Z','#c9964a','none',0)+st('M0,-58 V-96','#96653a',5)+pf('M0,-96 L34,-84 L0,-72Z','#ff7f7a'))
  +stand(600,686,.78,sitting('joy','plain',-10))+at(890,690,.8,shell())+ball(1010,684,30)+at(400,700,.6,shell('#d9c1f2','#a183c4')),
 woods:()=>sky('#8fd0a0','#d5efc0')+many(7,i=>`<path d="M${40+i*190},-10 h${40+i%3*10} l8,520 h-${60+i%3*10}Z" fill="#6fae83"/>`)
  +`<path d="M640,-20 L300,560 H560 L800,-20Z M900,-20 L700,560 H880 L1010,-20Z" fill="#fff8c9" opacity=".38"/>`
  +at(120,420,2.1,pine('#3b8a5e','#256543'))+at(1080,420,2.2,pine('#3b8a5e','#256543'))+at(300,440,1.4,pine('#56a677','#357a53'))+at(890,440,1.5,pine('#56a677','#357a53'))
  +pf('M0,540 Q340,480 640,528 T1200,510 V750 H0Z','#5a9e55')+pf('M430,750 C470,650 560,600 590,524 H660 C680,610 760,660 830,750Z','#d9b98a')
  +many(3,i=>at([190,250,1010][i],[640,664,650][i],[1.1,.7,1][i],path('M-14,0 V40 Q0,48 14,40 V0Z','#fff3df','#cdb893',4)+path('M-46,4 C-44,-46 44,-46 46,4 Q0,20 -46,4Z','#e5564f','#a5322f',5)+dots([[-20,-14,6],[6,-24,7],[26,-8,5]],'#fff',1)))
  +many(8,i=>spark(180+i*120,250+(i*97)%200,.4))+stand(620,694,.78,sitting('curious','plain',4))+butterfly(850,300,.9,'#ffd34d'),
 mountain:()=>sky('#7fb4e8','#dff1ff')+pf('M-40,560 L240,170 L430,420 L620,110 L860,420 L1010,240 L1260,560Z','#8fa9d6')+pf('M240,170 L330,288 L286,276 L250,312 L206,264 L168,270Z M620,110 L722,242 L664,228 L620,274 L572,216 L530,232Z M1010,240 L1080,330 L1030,316 L996,346 L952,302Z','#fff')
  +at(110,480,1.5,pine('#4f94a0','#2f6b78','#fff'))+at(1080,480,1.7,pine('#4f94a0','#2f6b78','#fff'))+at(270,500,1,pine('#4f94a0','#2f6b78','#fff'))
  +pf('M0,560 Q300,490 640,548 T1200,520 V750 H0Z','#fff')+pf('M0,640 Q400,590 760,640 T1200,620 V750 H0Z','#e3f0fd')
  +at(1020,600,1.05,`<circle cy="60" r="62" fill="#fff" stroke="#b7cfe8" stroke-width="6"/><circle cy="-34" r="44" fill="#fff" stroke="#b7cfe8" stroke-width="6"/><circle cx="-14" cy="-44" r="5" fill="#333"/><circle cx="14" cy="-44" r="5" fill="#333"/>`+pf('M0,-34 L34,-26 L0,-20Z','#ff934f')+st('M-18,-14 Q0,0 18,-14','#333',4)+st('M-56,40 L-104,6 M56,40 L104,10','#8a5a38',7))
  +dots(many(34,i=>`${(i*173)%1200},${(i*109)%560} `).trim().split(' ').map((p,i)=>[...p.split(',').map(Number),3+i%4]),'#fff',.95)+shade(560,690,210)+at(560-442*.78,160,.78,run('joy','plain'),-2),
 moon:()=>sky('#2b2162','#7a55b5')+dots(STARS)+at(970,170,1,`<circle r="86" fill="#6fc3e8"/>`+clip('<circle r="86"/>',pf('M-90,-20 C-50,-60 -20,-30 -30,0 C-40,30 -70,30 -90,20Z M10,-80 C50,-70 60,-40 30,-24 C10,-20 0,-50 10,-80Z M0,30 C40,10 80,30 60,80 H10Z','#7fd08c')))
  +at(210,200,.8,`<circle r="54" fill="#ffb38a"/><ellipse rx="100" ry="22" fill="none" stroke="#ffe0b8" stroke-width="12" transform="rotate(-18)"/>`+pf('M-51,14 A54,54 0 0 1 50,-19 Z','#ffb38a'))
  +oval(600,900,900,360,'#d9d2f0')+[[190,660,80,22],[960,650,100,26],[380,720,60,14],[820,720,50,12]].map(([x,y,a,b])=>oval(x,y,a,b,'#b9aede')+oval(x,y+5,a-14,b-8,'#a798d2')).join('')
  +at(200,540,.9,st('M0,120 V-70','#fff',8)+path('M4,-68 H98 V-4 H4Z','#ff8fb0','#c95a80',5)+heart('#fff')(50,-34,1.1))
  +`<circle cx="600" cy="310" r="196" fill="#bfe6ff" opacity=".28"/>`+stand(600,640,.76,sitting('joy','plain',-12))+`<circle cx="600" cy="310" r="196" fill="none" stroke="#fff" stroke-width="7" opacity=".85"/><path d="M462,216 q30,-52 84,-72" fill="none" stroke="#fff" stroke-width="13" stroke-linecap="round" opacity=".85"/>`+spark(800,110,1)+spark(400,90,.7),
 lighthouse:()=>sky('#ff9a8b','#ffd9b0')+`<circle cx="330" cy="400" r="90" fill="#fff0c0"/>`+cloud(200,160,1,'#ffe9dc')+cloud(560,110,.8,'#ffe9dc')
  +box(0,420,1200,330,'#5b7fc0','none',0)+st('M100,470 q24,-14 48,0 t48,0 M420,500 q24,-14 48,0 t48,0 M250,560 q24,-14 48,0 t48,0','#ffd9c4',7)
  +`<path d="M930,170 L-20,20 V250Z" fill="#fff6c9" opacity=".5"/>`
  +pf('M640,750 C660,600 760,520 900,510 C1060,500 1160,540 1220,600 V750Z','#4f8f6a')+at(930,330,1,path('M-62,190 L-42,-116 H42 L62,190Z','#fff','#c4b3a8',6)+clip('<path d="M-62,190 L-42,-116 H42 L62,190Z"/>',box(-80,-60,160,56,'#e5564f','none',0)+box(-80,56,160,60,'#e5564f','none',0))+path('M-14,190 V152 a14,14 0 0 1 28,0 V190Z','#7c4a3a','none',0)+box(-54,-132,108,18,'#5a4a55','none',5)+box(-34,-186,68,54,'#ffe27a','#5a4a55',4,6)+path('M-46,-184 L0,-228 L46,-184Z','#e5564f','#a5322f',6))
  +pf('M0,650 Q300,600 640,640 T1200,640 V750 H0Z','#6bb07f')+many(9,i=>flower(['#fff','#ffd9e4'][i%2])(60+i*140,690+(i%3)*18,1))+stand(470,704,.8,sitting('love','plain',-8))+st('M640,190 q18,-20 36,0 q18,-20 36,0 M730,260 q14,-16 28,0 q14,-16 28,0','#fff',7),
 orchard:()=>sky('#ffc46b','#ffe9b8')+pf('M0,440 Q260,360 560,420 T1200,390 V750 H0Z','#e89a4a')+[[180,440,2],[1010,440,2.1],[430,420,1.2],[790,420,1.2]].map(([x,y,k],i)=>at(x,y,k,tree(['#d9542f','#e0702f','#efa03a','#c9472f'][i],['#96331a','#9c4516','#b06b14','#8a2a18'][i],i<2?'#ffd34d':''))).join('')
  +pf('M0,580 Q320,530 660,570 T1200,556 V750 H0Z','#c9762f')+at(920,630,1.15,heap((x,y)=>apple(x,y,.95))+crate())+at(210,650,1.4,path('M-40,20 C-60,-30 60,-30 40,20 Q0,34 -40,20Z','#f0772b','#b04f12',4)+st('M-14,-14 Q-22,4 -14,24 M14,-14 Q22,4 14,24','#b04f12',3)+st('M0,-16 q0,-12 9,-15','#4f8a3f',6))
  +stand(560,694,.78,sitting('joy','plain',2))+[[330,300,1.2,20],[720,150,1.3,-30],[860,280,1,50],[520,110,1.1,10],[100,570,1,0],[760,700,1.2,30],[370,720,1,80],[1100,690,1,-20]].map(([x,y,k,r],i)=>at(x,y,k,leaf(['#d9542f','#ffd34d','#b8391f'][i%3])(0,0,1),r)).join(''),
 campfire:()=>sky('#10324a','#1f6a72')+dots(STARS)+moon(1040,130,1)+[[90,470,1.7],[260,480,1.2],[1120,480,1.6],[960,470,1.1]].map(([x,y,k])=>at(x,y,k,pine('#1d5a58','#123f44'))).join('')
  +pf('M0,540 Q340,500 640,530 T1200,520 V750 H0Z','#1c4b48')+at(150,560,1.5,tent())+glow(850,610,330,'#ffb347',.6)
  +stand(500,700,.84,loaf('happy','plain'))+at(880,650,1.35,fire())+at(1040,672,1,path('M-80,-20 H80 V24 H-80Z','#8a5a38','#5a3820',6)+oval(80,2,13,22,'#d9a263','#5a3820',5))
  +st('M1040,650 L950,540','#c99a63',8)+box(926,508,38,34,'#fff8ee','#d9c6ac',10,4)+dots([[830,440,5],[880,390,4],[846,340,3.5],[910,460,4]],'#ffcf6b',1),
 meadow:()=>sky('#ffb3cf','#ffe6ee')+cloud(240,130,1.2)+cloud(930,170,1.4)+pf('M0,430 Q280,330 600,410 T1200,370 V750 H0Z','#a9d98a')+pf('M0,540 Q320,470 660,530 T1200,500 V750 H0Z','#86c56f')
  +many(46,i=>{const y=560+(i*61)%180,x=(i*191)%1200;return st(`M${x},${y} v26`,'#4f9a5a',4)+flower(['#ff7fb0','#fff','#c9a7ff','#ff9f7f'][i%4])(x,y,1+(y-560)/160);})
  +at(600-442*.8,140,.8,run('joy','plain'),-2)+butterfly(310,260,1.1,'#8f7be8')+butterfly(920,330,.9,'#ff9f4d')+butterfly(1050,240,.7,'#5fb0ea')
  +many(12,i=>flower(['#ff7fb0','#fff','#c9a7ff'][i%3])(40+i*104,724+(i%2)*14,1.8)),
 market:()=>sky('#f7e08a','#fff5cf')+pf('M0,330 H120 V230 H260 V300 H380 V200 H540 V290 H700 V220 H850 V310 H980 V210 H1110 V280 H1200 V600 H0Z','#f0c765')
  +box(0,560,1200,190,'#d9a878','none',0)+st('M0,620 H1200 M0,686 H1200 M160,560 V620 M480,560 V620 M900,560 V620 M300,620 V686 M720,620 V686 M1060,620 V686','#c48f5e',4)
  +[[215,'#e5564f','#a5322f'],[985,'#4aa86a','#2f7a49']].map(([x,c,l])=>st(`M${x-160},250 V600 M${x+160},250 V600`,'#a0683f',13)+box(x-176,440,352,130,'#c98b52','#8a5630',6,6)+many(6,i=>path(`M${x-192+i*64},220 l${i<3?12:0},-90 h${52} l${i<3?0:12},90 v24 a32,24 0 0 1 -64,0Z`,i%2?'#fff':c,l,4))).join('')
  +heap((x,y)=>apple(150+x,440+y,.9))+heap((x,y)=>apple(280+x*.8,440+y,.75,'#ffb03a','#c97812'))+[-50,-20,10].map((x,i)=>carrot(920+x,404,1.1,150+i*14)).join('')+[-40,0,40].map(x=>at(1064+x,424,1,path('M-26,16 C-44,-24 -16,-40 0,-30 C16,-40 44,-24 26,16 Q0,28 -26,16Z','#8fd07a','#4f9a4a',4))).join('')
  +stand(600,700,.8,sitting('stars','plain',-10))+at(860,640,1,path('M-50,50 L-40,-30 H40 L50,50Z','#6fb3d9','#3f7da3',5))+[[-26,-34],[4,-62],[30,-30]].map(([x,y])=>sunflower(860+x,640+y,.9)).join('')+at(860,640,1,path('M-46,20 H46 L50,50 H-50Z M-42,-14 H42 L46,20 H-46Z','#6fb3d9','none',0))
  +path('M0,60 Q300,130 600,70 T1200,60','none','#b98a56',5)+many(12,i=>pf(`M${40+i*100},${rope(62+i*100)-2} h44 l-22,42Z`,['#e5564f','#fff','#4aa86a','#5b8def'][i%4])),
 clouds:()=>sky('#8f9df0','#f3d3ff')+`<path d="M-60,700 A680,640 0 0 1 1260,700" fill="none" stroke="#ff9fb8" stroke-width="30" opacity=".75"/><path d="M-30,700 A650,610 0 0 1 1230,700" fill="none" stroke="#ffe08a" stroke-width="30" opacity=".75"/><path d="M0,700 A620,580 0 0 1 1200,700" fill="none" stroke="#9fe3c4" stroke-width="30" opacity=".75"/>`
  +cloud(170,330,1.5,'#fff',.8)+cloud(1030,300,1.6,'#fff',.8)+cloud(130,690,3,'#e6dcff')+cloud(1080,700,3.2,'#e6dcff')+cloud(600,740,4.6,'#fff')+cloud(330,740,2.6,'#fff')+cloud(880,745,2.7,'#fff')
  +oval(600,600,130,13,'#d3c5f2')+at(600-400*.76,20,.76,sitting('zoomies','plain',-20),0)+st('M428,540 q-22,20 -48,20 M772,540 q22,20 48,20 M452,580 q-14,12 -30,12 M748,580 q14,12 30,12','#fff',9)+spark(330,150,1.1)+spark(860,120,.9)+spark(960,470,.7)+spark(240,500,.7),
};
// every dream sits in a soft ring of cloud
const edge=[[0,30,1.2],[150,-14,1.1],[1200,40,1.3],[1060,-16,1.1],[-10,740,1.4],[1210,740,1.4]].map(([x,y,k])=>cloud(x,y,k,'#fff',.72)).join('');
fs.mkdirSync(out,{recursive:true});
await Promise.all(Object.entries(PLACES).map(([code,draw])=>sharp(Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 750" width="1200" height="750">${draw()}${edge}</svg>`)).png({palette:true,colours:200,dither:.7,effort:10}).toFile(`${out}${code}.png`)));
