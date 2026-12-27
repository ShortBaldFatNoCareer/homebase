// Redraws the server's emoji and stickers. Run: npm i sharp opentype.js wawoff2 @fontsource/fredoka && node tools/draw_emoji.mjs
// Discord's limits: emoji 128x128 and 256 KB, stickers exactly 320x320 and 512 KB.
import {createRequire} from 'module'; const require=createRequire(import.meta.url); const sharp=require('sharp'); import fs from 'fs';
import {bone,cheer,cheerPaws,head,heart,hug,nap,neck,path,print,run,sit,sitting,tail,wearHat} from './wilson.mjs';
import {at,cut,thing,zs} from './props.mjs';
import {label} from './lettering.mjs';
const folder=name=>{const out=new URL(`../homebase/assets/${name}/`, import.meta.url).pathname;fs.mkdirSync(out,{recursive:true});return out;};
const emoji=folder('emoji'),stickers=folder('stickers');
const page=(view,size,t,r)=>Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="${view}" width="${size}" height="${size}">${cut(t,r)}</svg>`);
const face=(m,o='plain',extra='',view='192 66 416 416')=>[view,head(m,o,{big:1.18})+extra,15];
const item=t=>['-88 -88 176 176',t,6];
const TALL='150 -28 500 500'; // room for a hat
const mark=(t,x,y,size,c)=>label(t,x,y,size,c,{middle:true,edge:'#fff',sw:16});
const tear=s=>`<g transform="translate(${400+s*150},300) scale(${s},1) rotate(-24)">${path('M0,-44 C26,-8 34,6 34,24 a34,34 0 0 1 -68,0 C-34,6 -26,-8 0,-44Z','#6cc3ff','#2f86c9',6)}</g>`;
const EMOJI={
 wilson_happy:face('happy'),wilson_love:face('love','plain',heart('#ef5f86')(562,128,2.5),'188 46 430 430'),wilson_wow:face('stars','plain','','170 42 460 460'),wilson_wink:face('wink'),wilson_lol:face('zoomies','plain',tear(1)+tear(-1),'150 32 500 500'),wilson_hmm:face('curious','plain',mark('?',576,190,190,'#7a5fe0'),'192 40 442 442'),
 wilson_cool:face('content','shades'),wilson_party:face('joy','party','',TALL),wilson_king:face('proud','crown','',TALL),wilson_chef:[TALL,head('joy','plain',{big:1.18})+wearHat('chef').replaceAll('#b9ab9a','#8a7a68'),15],wilson_sleepy:face('sleepy','plain',zs(520,58,1.5),'190 -42 516 516'),
 paw:item(print(0,-6,4.6).replaceAll('#fff','#7a5fe0')),bone:item(at(0,2,.82,bone.replace('"#fff"/>','"#fff3dc" stroke="#a5743f" stroke-width="11"/>'),-24)),treat_coin:item(thing('coin',0,0,1.18)),bowl:item(thing('bowl',0,-8,1.05)),
 broom:item(thing('broom',0,0,1.05)),gift:item(thing('gift',0,6,1.12)),house:item(thing('house',0,4,1.16)),love_note:item(thing('envelope',0,0,1.12)),flame:item(thing('flame',0,2,1.12)),star:item(thing('star',0,2,1.2)),
 heart:item(heart('#ef5f86')(0,4,4)),dream:item(thing('dream',0,8,.98)),dinner:item(thing('pot',0,18,.95)),groceries:item(thing('bag',0,16,.84)),workout:item(thing('dumbbell',0,0,1)),bill:item(thing('bill',0,2,1.15)),calendar:item(thing('calendar',0,2,1.2)),
};
const say=(words,y,size,fill)=>label(words,400,y,size,fill,{middle:true,edge:'#fff',sw:size/3.2});
const STICKERS={
 good_job:sitting('stars','paws',-14,{legs:[],mid:cheer,front:cheerPaws})+say('Good job!',800,150,'#7a5fe0'),
 love_you:sitting('love','paws',-10,hug(heart('#ef5f86')(400,548,4.6),70,552))+heart('#ef5f86')(150,250,4)+heart('#ef5f86')(660,200,3)+say('Love you',800,160,'#e2445c'),
 thank_you:sitting('joy','paws',-10,hug(thing('envelope',400,540,1.5)))+say('Thank you',800,150,'#2f8f9e'),
 on_my_way:at(-60,60,.98,run('zoomies','paws'))+say('On my way',800,142,'#e5703a'),
 goodnight:nap('sleepy','paws')+zs(520,300,2)+say('Goodnight',800,150,'#5f6fc4'),
};
const wag=i=>{const a=Math.sin(i*Math.PI/4);return ['60 60 680 680',tail(-6+22*a)+sit('paws')+`<g transform="rotate(${-2.5*a} 400 420)">${neck('paws')}${head('happy','paws')}</g>`,16];};
const dash=i=>{const a=Math.sin(i*Math.PI/4);return ['60 -10 800 800',`<g transform="translate(0,${60-34*Math.abs(a)}) rotate(${5*a} 460 400)">${run('zoomies','paws',{gait:45*(1-Math.abs(a))})}</g>`,18];};
const still=([view,t,r],size,file)=>sharp(page(view,size*2,t,r)).resize(size).png({palette:true,effort:10}).toFile(file);
const moving=async(frame,file)=>{const f=await Promise.all(Array.from({length:8},(_,i)=>sharp(page(frame(i)[0],256,frame(i)[1],frame(i)[2])).resize(128).png().toBuffer()));
 await sharp(f,{join:{animated:true}}).gif({delay:Array(8).fill(70),loop:0,colours:96}).toFile(file);};
await Promise.all([...Object.entries(EMOJI).map(([k,v])=>still(v,128,`${emoji}${k}.png`)),...Object.entries(STICKERS).map(([k,t])=>still(['-40 4 880 880',t,18],320,`${stickers}${k}.png`)),
 moving(wag,`${emoji}wilson_wag.gif`),moving(dash,`${emoji}wilson_zoomies.gif`)]);
