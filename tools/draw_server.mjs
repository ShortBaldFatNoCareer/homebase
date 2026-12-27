// Redraws the room headers and the server's own pictures. Run: npm i sharp opentype.js wawoff2 @fontsource/fredoka && node tools/draw_server.mjs
import {createRequire} from 'module'; const require=createRequire(import.meta.url); const sharp=require('sharp'); import fs from 'fs';
import {arm,ball,behind,cheer,cheerPaws,fist,flower,glasses,head,heart,hug,loaf,neck,palm,path,pf,print,sitting,run,wearHat} from './wilson.mjs';
import {apple,at,box,cut,dots,fade,glow,many,oval,plant,sofa,spark,thing,tree} from './props.mjs';
import {label} from './lettering.mjs';
const folder=name=>{const out=new URL(`../homebase/assets/${name}/`, import.meta.url).pathname;fs.mkdirSync(out,{recursive:true});return out;};
const rooms=folder('rooms'),plans=folder('plans'),server=folder('server');
const save=(w,h,t,file,size=w)=>sharp(Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}">${t}</svg>`)).resize(size).png({palette:true,colours:200,dither:.7,effort:10}).toFile(file);
const sheet=(w,h,a,b)=>fade(a,b,f=>box(0,0,w,h,f,'none',0),'x2="1" y2="1"');
const prints=(w,h,c,o=.12)=>`<g opacity="${o}">${many(Math.ceil(w/150)*Math.ceil(h/130),i=>{const n=Math.ceil(w/150),r=Math.floor(i/n);return at(i%n*150+(r%2)*75+30,r*130+50,1.5,print(0,0,1).replaceAll('#fff',c),(i*47)%50-25);})}</g>`;
const o='paws';
const ROOMS={ // file: [title, line under it, from, to, dark, picture]
 'start-here':['Start here','What to tap, and where','#b7ecd0','#7fcfa8','#1f5a45',()=>at(930-400*.56,-8,.56,sitting('curious',o,-10,hug(thing('map',400,536,1.7),124)))+at(720,130,.8,thing('house'))+at(1130,150,.7,thing('star'))],
 today:['Today','Chores, dinner and Wilson','#ffcf7a','#ff9f8f','#7a3a2a',()=>oval(930,392,250,40,'#e5706a')+oval(930,386,222,28,'#ffb3a6')+at(930-400*.6,-28,.6,loaf('joy',o))+ball(1130,366,24)+heart('#ef5f86')(740,110,1.8)+heart('#ef5f86')(1110,90,1.4)],
 calendar:['Calendar','See and add your plans','#ffc2d4','#ff9fb0','#8a2f52',()=>at(1010-400*.56,-8,.56,sitting('happy',o,-10,{legs:[344],mid:arm(-1,[194,486],[144,352]),front:palm(140,332,-14)}))+at(745,214,1.5,thing('calendar'))],
 bills:['Bills','Tap Paid and split it','#ffe6a0','#f5c65f','#6d4a12',()=>behind(930,-6,.62,'content',o,266,box(690,264,480,30,'#d9a263','#96653a',8,5)+box(710,294,440,120,'#c98f58','#96653a',0,5),glasses)+at(740,216,.85,thing('bill'))+at(1118,228,.62,thing('coin'))+at(1118,212,.62,thing('coin'))],
 rewards:['Rewards','Spend points on treats','#d9c6ff','#ab8cf2','#452f86',()=>behind(930,-34,.62,'stars',o,232,box(716,262,428,160,'#ef6f8e','#b0415e',6,7)+box(690,230,480,54,'#ff8fa9','#b0415e',10,7)+box(896,230,68,190,'#ffd34d','#c98d12',0,5))+spark(700,120,1.3,'#fff')+spark(1160,100,1.6,'#fff')+heart('#ff5f86')(1120,180,1.5)],
 chat:['Chat','Hellos, news and chatter','#a9e3d6','#6fc3c0','#1f5a5c',()=>at(930,300,1.15,sofa('#f0a07c','#b5603f','#f8bd9c'))+at(930-400*.52,16,.52,loaf('happy',o))+at(700,120,.85,thing('thanks'))+at(1150,340,.8,plant())],
 groceries:['Groceries','Tap things off as you shop','#cdeb9a','#8fcf80','#2f5a2c',()=>behind(930,-20,.62,'stars',o,246,path('M700,236 L738,254 L776,236 L814,254 L852,236 L890,254 L930,236 L968,254 L1006,236 L1044,254 L1082,236 L1120,254 L1158,236 L1136,420 H722Z','#d9a96f','#96653a',7)+print(930,322,2.8))],
 photos:['Photos','Our favorite moments','#b9cdfb','#9aa0f0','#2f3a80',()=>at(930-400*.56,-8,.56,sitting('wink',o,-10,hug(thing('camera',400,536,1.45))))+[[715,110,-8,'#ffd0dd',heart('#ef6f8e')(0,-8,1.6)],[1130,120,9,'#c8f0dc',pf('M-44,34 V10 L-14,-20 L10,6 L24,-6 L44,16 V34Z','#5fae78')]].map(([x,y,r,c,t])=>at(x,y,1,box(-56,-62,112,130,'#fff','#8f9fd8',4)+box(-44,-50,88,84,c,'none',2)+t,r)).join('')],
 fitness:['Fitness','Workouts and food, your way','#ffc9a0','#ff9270','#7a2f22',()=>oval(930,388,250,30,'#e5604f')+oval(930,382,224,20,'#ff9f8a')+at(930-400*.56,-14,.56,sitting('joy',o,-10,{legs:[344],mid:arm(1,[606,486],[656,352]),front:wearHat('sweatband')+at(658,322,.95,thing('dumbbell',0,0,1,24))+fist(658,326,4)}))+oval(738,352,72,14,'#c25340')+at(704,302,.78,thing('fruit'))+at(772,300,1,apple(0,0,1.9,'#8fd07a','#4f9a4a'))+apple(738,288,1.8,'#ffb13d','#c9781a')+path('M660,318 H816 Q806,372 768,374 H708 Q670,372 660,318Z','#fff','#a9b6cc',6)],
};
const mat=(x,c,l)=>path(`M${x-250},366 H${x+210} L${x+250},392 H${x-210}Z`,c,l,5);
const band=wearHat('sweatband');
const PLANS={ // the starter workouts, drawn like the rooms
 home:['Home basics','No equipment needed','#b7ecd0','#7fcfa8','#1f5a45',()=>mat(930,'#9c86f0','#6a55c4')+at(930-400*.55,-6,.55,sitting('joy',o,-10,{legs:[],mid:cheer,front:band+cheerPaws}))],
 dumbbells:['Dumbbells','A short session at home','#d9c6ff','#ab8cf2','#452f86',()=>mat(930,'#ffb04d','#c07a1f')+at(930-400*.55,-6,.55,sitting('proud',o,-10,{legs:[],mid:cheer,front:band+[-1,1].map(d=>at(400+d*258,322,.95,thing('dumbbell',0,0,1,24))+fist(400+d*258,326,d*4)).join('')}))],
 gym:['Gym','A full body day','#b9cdfb','#9aa0f0','#2f3a80',()=>oval(930,384,210,16,'#7d84d8')+at(930-400*.55,-6,.55,sitting('stars',o,-10,{legs:[],mid:cheer+box(20,318,760,16,'#8d949e','#4f5663',6),front:band+[-1,1].map(d=>box(400+d*318-15,250,30,152,'#e5564f','#a5322f',9,6)+box(400+d*352-11,276,22,100,'#ff8f7f','#a5322f',8,6)+fist(400+d*250,326,d*4)).join('')}))],
 stretch:['Walk and stretch','Easy does it','#a9e3d6','#6fc3c0','#1f5a5c',()=>mat(930,'#ff9fb8','#c25a78')+at(930-400*.56,-14,.56,loaf('cosy',o))+heart('#ef5f86')(1130,120,1.4)+heart('#ef5f86')(1172,170,.9)],
 jog:['Walk to jog','A little further each week','#ffe6a0','#f5c65f','#6d4a12',()=>oval(940,384,250,18,'#d9a53f')+at(940-430*.56,-2,.56,run('joy',o,{gait:14})+at(-96,0,1,band))],
};
const header=([title,line,a,b,ink,draw])=>sheet(1200,400,a,b)+prints(660,400,'#fff',.2)+draw()+label(title,60,212,title.length>12?88:98,'#fff',{edge:ink,sw:18})+label(line,64,282,39,ink);
// the house at dusk, wide enough to crop
const HILL=(w,h)=>sheet(w,h,'#6a5fd0','#ffb39a')+dots(many(30,i=>`${(i*317+i*i*71)%w} ${(i*89+i*i*37)%Math.round(h*.45)},`).split(',').filter(Boolean).map((p,i)=>[...p.trim().split(' ').map(Number),2+i%3]))
 +pf(`M0,${h*.66} Q${w*.25},${h*.54} ${w*.55},${h*.64} T${w},${h*.6} V${h} H0Z`,'#7a86c9')+pf(`M0,${h*.78} Q${w*.35},${h*.7} ${w*.6},${h*.77} T${w},${h*.74} V${h} H0Z`,'#5fae88');
const bigHouse=(x,y,k)=>glow(x,y-20*k,260*k,'#ffe08a',.55)+at(x,y,k,thing('house',0,-60,2.6)+box(-104,-60,44,44,'#ffe27a','#c9a878',4,5)+box(60,-60,44,44,'#ffe27a','#c9a878',4,5));
const flowers=(w,h)=>many(Math.ceil(w/90),i=>flower(['#fff','#ffb3cf','#ffd34d'][i%3])(i*90+30,h-20-(i%3)*(h>1000?22:9),1.3));
// Discord cuts both to a circle and shows them tiny, so the server is his house in the day and the bot is his face on purple
const HOME=sheet(1024,1024,'#bdf0ee','#4fb7cf')+pf('M0,860 Q512,760 1024,860 V1024 H0Z','#7ccf8a')
 +box(688,130,96,220,'#a5322f','#7a2420',10,14)+path('M176,1060 V400 L512,110 L848,400 V1060Z','#fff3df','#c9a878',14)
 +path('M262,850 V600 C262,290 762,290 762,600 V850Z','#ffcf5c','#8a5a38',20)
 +path('M512,52 L60,440 Q40,486 92,490 Q140,488 160,470 L512,190 L864,470 Q884,488 932,490 Q984,486 964,440Z','#e5564f','#a5322f',16)
 +heart('#fff')(512,136,2.6)
 +behind(512,258,1.2,'joy',o,822,box(176,850,672,200,'#e5564f','#a5322f',0,14)+box(206,812,612,58,'#f4e6c8','#8a5a38',22,14)+many(3,i=>print(352+i*160,934,2.8)));
const LOGO=sheet(1024,1024,'#a893f5','#5f3bb0')+cut(at(512-400*2.02,-16,2.02,neck(o)+head('happy',o)),26);
await Promise.all([
 ...[[rooms,ROOMS],[plans,PLANS]].flatMap(([where,all])=>Object.entries(all).map(([k,r])=>save(1200,400,header(r),`${where}${k}.png`))),
 save(1024,1024,HOME,`${server}icon.png`,512),
 save(1024,1024,LOGO,`${server}bot_logo.png`,512),
 save(960,540,HILL(960,540)+at(110,410,1.5,tree('#5fae78','#37745a'))+bigHouse(300,400,1.15)+flowers(960,540)+at(640-400*.76,2,.76,sitting('joy',o,-10,{legs:[344],mid:arm(1,[606,486],[656,352]),front:palm(660,332,14)})),`${server}banner.png`),
 save(1920,1080,HILL(1920,1080)+at(180,800,2.6,tree('#5fae78','#37745a'))+at(1780,790,2.4,tree('#5fae78','#37745a'))+bigHouse(620,800,2.3)+flowers(1920,1080)+at(1240-400*1.5,10,1.5,sitting('joy',o,-10,{legs:[344],mid:arm(1,[606,486],[656,352]),front:palm(660,332,14)})),`${server}invite.png`),
 save(1360,480,HILL(1360,480)+flowers(1360,480)+bigHouse(470,350,1.12)+at(960-400*.82,-88,.82,loaf('happy',o)),`${server}profile_banner.png`),
 save(1600,640,sheet(1600,640,'#ffc2d4','#ff9fb0')+prints(1600,640,'#fff',.22)+thing('calendar',470,350,4.1)+many(17,i=>pf(`M${i*100-20},0 h86 l-43,70Z`,['#ffd34d','#fff','#7a5fe0','#7fd0a0'][i%4]))+at(1050-400*.92,-14,.92,sitting('stars',o,0,{side:0,legs:[],mid:cheer,front:cheerPaws}))+spark(1420,240,2,'#fff'),`${server}event.png`),
]);
