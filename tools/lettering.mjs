// Words as outlines, so they look the same on every machine. Fredoka is under the SIL Open Font License.
import {createRequire} from 'module'; const require=createRequire(import.meta.url); import fs from 'fs';
const file=require.resolve('@fontsource/fredoka/files/fredoka-latin-600-normal.woff2');
const font=require('opentype.js').parse(new Uint8Array(await require('wawoff2').decompress(fs.readFileSync(file))).buffer);
export const width=(words,size)=>font.getAdvanceWidth(words,size);
export const label=(words,x,y,size,fill,{middle=false,edge='',sw=0}={})=>`<path d="${font.getPath(words,middle?x-width(words,size)/2:x,y,size).toPathData(1)}" fill="${fill}"${edge&&` stroke="${edge}" stroke-width="${sw}" stroke-linejoin="round" paint-order="stroke"`}/>`;
