// Redraws the server's emoji and stickers. Run: npm i sharp opentype.js wawoff2 @fontsource/fredoka && node tools/draw_emoji.mjs
// Discord's limits: emoji 128x128 and 256 KB, stickers exactly 320x320 and 512 KB.
import {createRequire} from 'module'; const require=createRequire(import.meta.url); const sharp=require('sharp'); import fs from 'fs';
import {bone,cheer,cheerPaws,head,heart,hug,nap,neck,print,run,sit,sitting,tail,wearHat} from './wilson.mjs';
import {at,box,cut,DAYS,thing,zs} from './props.mjs';
import {label} from './lettering.mjs';
const folder=name=>{const out=new URL(`../homebase/assets/${name}/`, import.meta.url).pathname;fs.mkdirSync(out,{recursive:true});return out;};
const emoji=folder('emoji'),stickers=folder('stickers');
const page=(view,size,t,r)=>Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="${view}" width="${size}" height="${size}">${cut(t,r)}</svg>`);
const face=(m,o='plain',extra='')=>['0 -150 800 800',head(m,o,{big:1.18})+extra,15];
const item=t=>['-130 -130 260 260',t,6];
const mark=(t,x,y,size,c)=>label(t,x,y,size,c,{middle:true,edge:'#fff',sw:16});
const EMOJI={
 wilson_happy:face('happy'),wilson_love:face('love','plain',heart('#ef5f86')(562,128,2.5)),wilson_wow:face('stars'),wilson_wink:face('wink'),wilson_lol:['0 -150 800 800',`<g transform="rotate(-16 400 300)">${head('zoomies','plain',{big:1.18})}</g>`,15],wilson_hmm:face('curious','plain',mark('?',576,190,190,'#7a5fe0')),
 wilson_cool:face('content','shades'),wilson_party:face('joy','party'),wilson_king:face('proud','crown'),wilson_chef:['0 -150 800 800',head('joy','plain',{big:1.18})+wearHat('chef').replaceAll('#b9ab9a','#8a7a68'),15],wilson_sleepy:face('sleepy','plain',zs(520,58,1.5)),
 paw:item(print(0,-6,4.6).replaceAll('#fff','#7a5fe0')),bone:item(at(0,2,.82,bone.replace('"#fff"/>','"#fff3dc" stroke="#a5743f" stroke-width="11"/>'),-24)),treat_coin:item(thing('coin',0,0,1.18)),bowl:item(thing('bowl',0,-8,1.05)),
 broom:item(thing('broom',0,0,1.05)),gift:item(thing('gift',0,6,1.12)),house:item(thing('house',0,4,1.16)),love_note:item(thing('envelope',0,0,1.12)),flame:item(thing('flame',0,2,1.12)),star:item(thing('star',0,2,1.2)),
 heart:item(heart('#ef5f86')(0,4,4)),dream:item(thing('dream',0,8,.98)),dinner:item(thing('pot',0,18,.95)),groceries:item(thing('bag',0,16,.84)),workout:item(thing('dumbbell',0,0,1)),bill:item(thing('bill',0,2,1.15)),calendar:item(thing('calendar',0,2,1.2)),
 ...Object.fromEntries(['protein','vegetables','fruit','grains','dairy','water','leash','bath','camera','target','hands','hammer','hourglass','scales','suitcase','medal','level','check','plus','dice','undo','pencil'].map(n=>[n,item(thing(n))])),
};
// these fill their square and have no white edge: the bar's ten pieces must touch, and the dots sit in a row
const ON='#e76624',OFF='#8a8d96';
const pill=(end,c)=>`<clipPath id="p"><rect width="128" height="128"/></clipPath><g clip-path="url(#p)">${box({start:4,mid:-60,end:-124}[end],36,248,56,c,'none',28)}</g>`;
const PLAIN={
 ...Object.fromEntries(['start','mid','end'].flatMap(end=>[['on',ON],['off',OFF]].map(([n,c])=>[`bar_${end}_${n}`,pill(end,c)]))),
 ...Object.fromEntries(Object.entries({done:DAYS.done,away:DAYS.away,quiet:DAYS.quiet.replace('#3b322e','#8d817a').replace('#a8968a','#f4e9dc'),ahead:DAYS.next.replace('#5b4e47',OFF).replace('stroke-width="6"','stroke-width="9"')}).map(([n,t])=>[`dot_${n}`,at(64,64,1.05,t)])),
};
const say=(words,y,size,fill)=>label(words,400,y,size,fill,{middle:true,edge:'#fff',sw:size/3.2});
const STICKERS={
 good_job:sitting('stars','paws',-14,{legs:[],mid:cheer,front:cheerPaws})+say('Good job!',840,150,'#7a5fe0'),
 love_you:sitting('love','paws',-10,hug(heart('#ef5f86')(400,548,4.6),70,552))+heart('#ef5f86')(150,250,4)+heart('#ef5f86')(660,200,3)+say('Love you',840,160,'#e2445c'),
 thank_you:sitting('joy','paws',-10,hug(thing('envelope',400,540,1.5)))+say('Thank you',840,150,'#2f8f9e'),
 on_my_way:at(-60,60,.98,run('zoomies','paws'))+say('On my way',840,142,'#e5703a'),
 goodnight:nap('sleepy','paws')+zs(520,300,2)+say('Goodnight',840,150,'#5f6fc4'),
};
const wag=i=>{const a=Math.sin(i*Math.PI/4);return ['60 60 680 680',tail(-6+22*a)+sit('paws')+`<g transform="rotate(${-2.5*a} 400 420)">${neck('paws')}${head('happy','paws')}</g>`,16];};
const dash=i=>{const a=Math.sin(i*Math.PI/4);return ['22 -10 840 840',`<g transform="translate(0,${60-34*Math.abs(a)}) rotate(${5*a} 460 400)">${run('zoomies','paws',{gait:45*(1-Math.abs(a))})}</g>`,18];};
// trims to what is drawn, so every emoji fills its square with the same thin margin
const emote=async([view,t,r],file)=>{const art=await sharp(page(view,800,t,r)).trim().toBuffer(),m=3,clear={r:0,g:0,b:0,alpha:0};
 await sharp(art).resize(128-2*m,128-2*m,{fit:'contain',background:clear}).extend({top:m,bottom:m,left:m,right:m,background:clear}).png({palette:true,effort:10}).toFile(file);};
const sticker=(t,file)=>sharp(page('-55 24 910 910',640,t,18)).resize(320).png({palette:true,effort:10}).toFile(file);
const moving=async(frame,file)=>{const f=await Promise.all(Array.from({length:8},(_,i)=>sharp(page(frame(i)[0],256,frame(i)[1],frame(i)[2])).resize(128).png().toBuffer()));
 await sharp(f,{join:{animated:true}}).gif({delay:Array(8).fill(70),loop:0,colours:96}).toFile(file);};
await Promise.all([...Object.entries(PLAIN).map(([k,t])=>sharp(Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" width="512" height="512">${t}</svg>`)).resize(128).png({palette:true,effort:10}).toFile(`${emoji}${k}.png`)),
 ...Object.entries(EMOJI).map(([k,v])=>emote(v,`${emoji}${k}.png`)),...Object.entries(STICKERS).map(([k,t])=>sticker(t,`${stickers}${k}.png`)),
 moving(wag,`${emoji}wilson_wag.gif`),moving(dash,`${emoji}wilson_zoomies.gif`)]);
