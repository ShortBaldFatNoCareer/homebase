// Redraws the room headers and the server's own pictures. Run: npm i sharp opentype.js wawoff2 @fontsource/fredoka && node tools/draw_server.mjs
import {createRequire} from 'module'; const require=createRequire(import.meta.url); const sharp=require('sharp'); import fs from 'fs';
import {ball,flower,glasses,head,heart,limb,loaf,neck,path,pf,print,sit,sitting,st} from './wilson.mjs';
import {at,box,cloud,dots,fade,glow,many,oval,plant,sofa,spark,thing,tree} from './props.mjs';
import {label} from './lettering.mjs';
const folder=name=>{const out=new URL(`../homebase/assets/${name}/`, import.meta.url).pathname;fs.mkdirSync(out,{recursive:true});return out;};
const rooms=folder('rooms'),server=folder('server');
const save=(w,h,t,file,size=w)=>sharp(Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}">${t}</svg>`)).resize(size).png({palette:true,colours:200,dither:.7,effort:10}).toFile(file);
const sheet=(w,h,a,b)=>fade(a,b,f=>box(0,0,w,h,f,'none',0),'x2="1" y2="1"');
const prints=(w,h,c,o=.12)=>`<g opacity="${o}">${many(Math.ceil(w/150)*Math.ceil(h/130),i=>{const n=Math.ceil(w/150),r=Math.floor(i/n);return at(i%n*150+(r%2)*75+30,r*130+50,1.5,print(0,0,1).replaceAll('#fff',c),(i*47)%50-25);})}</g>`;
// Wilson looking over an edge: his body behind it, his paws on top
const peek=(x,y,k,m,o,edge,extra='')=>at(x-400*k,y-520*k,k,sit(o,[])+neck(o)+head(m,o)+extra)+edge+at(x-400*k,y-520*k,k,limb('M326,510 L306,524',306,526)+limb('M474,510 L494,524',494,526));
const o='paws';
const ROOMS={ // file: [title, line under it, from, to, dark, picture]
 'wilsons-spot':["Wilson's spot",'Today at a glance','#ffcf7a','#ff9f8f','#7a3a2a',()=>oval(930,392,250,40,'#e5706a')+oval(930,386,222,28,'#ffb3a6')+at(930-400*.6,-28,.6,loaf('joy',o))+ball(1130,366,24)+heart('#ef5f86')(740,110,1.8)+heart('#ef5f86')(1110,90,1.4)],
 'living-room':['Living room','Hellos, news and chatter','#a9e3d6','#6fc3c0','#1f5a5c',()=>at(930,300,1.15,sofa('#f0a07c','#b5603f','#f8bd9c'))+at(930-400*.52,16,.52,loaf('happy',o))+at(700,120,.85,thing('thanks'))+at(1150,340,.8,plant())],
 groceries:['Groceries','Tap things off as you shop','#cdeb9a','#8fcf80','#2f5a2c',()=>peek(930,250,.56,'stars',o,path('M700,236 L738,254 L776,236 L814,254 L852,236 L890,254 L930,236 L968,254 L1006,236 L1044,254 L1082,236 L1120,254 L1158,236 L1136,420 H722Z','#d9a96f','#96653a',7)+print(930,322,2.8))],
 'photo-wall':['Photo wall','Our favorite moments','#b9cdfb','#9aa0f0','#2f3a80',()=>at(930-400*.56,-8,.56,sitting('wink',o,-10,[])+thing('camera',400,520,1.45)+limb('M316,500 L290,530',296,540,20)+limb('M484,500 L510,530',504,540,-20))+[[715,110,-8,'#ffd0dd',heart('#ef6f8e')(0,-8,1.6)],[1130,120,9,'#c8f0dc',pf('M-44,34 V10 L-14,-20 L10,6 L24,-6 L44,16 V34Z','#5fae78')]].map(([x,y,r,c,t])=>at(x,y,1,box(-56,-62,112,130,'#fff','#8f9fd8',4)+box(-44,-50,88,84,c,'none',2)+t,r)).join('')],
 testing:['Testing room','Wilson tries new tricks here','#e3d6ff','#b9a0f5','#4a3590',()=>peek(930,280,.58,'curious',o,box(690,264,480,30,'#fff6e8','#9a86c9',8,5)+box(710,294,440,120,'#cbb8f7','#9a86c9',0,5),glasses)+at(740,214,1,path('M-14,-60 V-24 L-44,38 Q-46,48 -34,48 H34 Q46,48 44,38 L14,-24 V-60Z','#fff','#7a6bb0',6)+pf('M-26,8 H26 L39,36 Q40,43 32,43 H-32 Q-40,43 -39,36Z','#7fd0a0')+st('M-20,-60 H20','#7a6bb0',9)+dots([[-8,-76,7],[8,-92,5]],'#7fd0a0',1))+at(1120,224,.95,thing('mug'))],
};
const header=([title,line,a,b,ink,draw])=>sheet(1200,400,a,b)+prints(660,400,'#fff',.2)+draw()+label(title,60,212,title.length>12?88:98,'#fff',{edge:ink,sw:18})+label(line,64,282,39,ink);
// the house at dusk, wide enough to crop
const HILL=(w,h)=>sheet(w,h,'#6a5fd0','#ffb39a')+dots(many(30,i=>`${(i*317+i*i*71)%w} ${(i*89+i*i*37)%Math.round(h*.45)},`).split(',').filter(Boolean).map((p,i)=>[...p.trim().split(' ').map(Number),2+i%3]))
 +pf(`M0,${h*.66} Q${w*.25},${h*.54} ${w*.55},${h*.64} T${w},${h*.6} V${h} H0Z`,'#7a86c9')+pf(`M0,${h*.78} Q${w*.35},${h*.7} ${w*.6},${h*.77} T${w},${h*.74} V${h} H0Z`,'#5fae88');
const bigHouse=(x,y,k)=>glow(x,y-20*k,260*k,'#ffe08a',.55)+at(x,y,k,thing('house',0,-60,2.6)+box(-104,-60,44,44,'#ffe27a','#c9a878',4,5)+box(60,-60,44,44,'#ffe27a','#c9a878',4,5));
const flowers=(w,h)=>many(Math.ceil(w/90),i=>flower(['#fff','#ffb3cf','#ffd34d'][i%3])(i*90+30,h-20-(i%3)*(h>1000?22:9),1.3));
await Promise.all([
 ...Object.entries(ROOMS).map(([k,r])=>save(1200,400,header(r),`${rooms}${k}.png`)),
 // Discord cuts the icon to a circle, so everything that matters stays in the middle
 save(1024,1024,sheet(1024,1024,'#9c86f0','#6a45b8')+`<circle cx="512" cy="512" r="430" fill="#fff" opacity=".12"/>`+at(512-400*1.62,-6,1.62,sit(o)+neck(o)+head('happy',o)),`${server}icon.png`,512),
 save(960,540,HILL(960,540)+at(110,410,1.5,tree('#5fae78','#37745a'))+bigHouse(300,420,.9)+flowers(960,540)+at(650-400*.66,60,.66,sitting('joy',o,-10)),`${server}banner.png`),
 save(1920,1080,HILL(1920,1080)+at(180,800,2.6,tree('#5fae78','#37745a'))+at(1780,790,2.4,tree('#5fae78','#37745a'))+bigHouse(620,840,1.8)+flowers(1920,1080)+at(1240-400*1.25,150,1.25,sitting('joy',o,-10)),`${server}invite.png`),
 save(1360,480,HILL(1360,480)+bigHouse(480,370,.8)+flowers(1360,480)+at(1000-400*.6,40,.6,loaf('happy',o))+cloud(700,90,.9,'#fff',.5),`${server}profile_banner.png`),
 save(1600,640,sheet(1600,640,'#ffc2d4','#ff9fb0')+prints(1600,640,'#fff',.22)+thing('calendar',430,330,3.2)+many(17,i=>pf(`M${i*100-20},0 h86 l-43,70Z`,['#ffd34d','#fff','#7a5fe0','#7fd0a0'][i%4]))+at(1060-400*.8,56,.8,sitting('stars',o,26,[344])+limb('M474,500 C530,510 586,470 616,420',622,408,30))+spark(740,160,1.6,'#fff')+spark(1420,240,2,'#fff'),`${server}event.png`),
]);
