import { useEffect,useRef,useState } from "react";
import { Link } from "react-router-dom";
import { Camera,ImagePlus,TextCursorInput,ArrowUp,Trash2 } from "lucide-react";
import { Scene } from "../../design-system/Food";
import { api } from "../../lib/api";
import { prepareImage } from "../../lib/image";
import EnvelopeView from "../../components/Envelope";
import type { Envelope, MenuLine } from "../../lib/types";

export default function ScanPage(){
 const [pages,setPages]=useState<{blob:Blob;url:string}[]>([]), [text,setText]=useState(""), [typing,setTyping]=useState(false);
 const [restaurant,setRestaurant]=useState(""),[lines,setLines]=useState<MenuLine[]|null>(null),[result,setResult]=useState<Envelope|null>(null);
 const [busy,setBusy]=useState(""),[error,setError]=useState("");
 const camera=useRef<HTMLInputElement>(null),upload=useRef<HTMLInputElement>(null), urls=useRef(new Set<string>());
 useEffect(()=>()=>{urls.current.forEach(url=>URL.revokeObjectURL(url))},[]);
 async function add(list:File[]){
  setBusy("Preparing pages");setError("");
  try{const prepared:typeof pages=[];for(const file of list.slice(0,5-pages.length)){const blob=await prepareImage(file),url=URL.createObjectURL(blob);urls.current.add(url);prepared.push({blob,url})}setPages(p=>[...p,...prepared].slice(0,5));}
  catch{setError("That photo could not be opened. Try another image or type the menu.")}finally{setBusy("")}
 }
 async function submit(){
  setBusy(lines?"Matching dishes and personalising your picks":"Reading the menu");setError("");
  try{if(lines){setResult(await api.rankMenu(lines,restaurant));}else{const review=await api.review(pages.map(p=>p.blob),text);setLines(review.items);}}
  catch(e){setError((e as Error).message)}finally{setBusy("")}
 }
 return <main className="stack"><div className="row between"><span className="eyebrow">Eat out</span><Link className="text-link" to="/cook">Cook at home</Link></div>
 <h1 className="page-title">{result?"Your menu picks":lines?"Check the menu":"At the table"}</h1>
 {error && <p role="alert">{error}</p>}
 {busy?<div role="status" className="stack"><Scene name="thinking"/><h2>{busy}…</h2><div className="shimmer" style={{height:64}}/></div>:
 result?<><EnvelopeView env={result}/><button className="btn btn-soft" onClick={()=>setResult(null)}>Back to menu</button></>:
 lines?<><p className="sub">Correct a dish name or remove it before we find your picks.</p>
 {lines.map((line,i)=><div key={i} className="field"><label htmlFor={"line"+i}>{line.matched?"Dish":"Check this dish"} {i+1}</label><div className="row"><input id={"line"+i} className="input" value={line.name} onChange={e=>setLines(lines.map((x,j)=>i===j?{name:e.target.value,price:x.price}:x))}/><button aria-label={"Remove dish "+(i+1)} onClick={()=>setLines(lines.filter((_,j)=>j!==i))}><Trash2/></button></div></div>)}
 <button className="btn btn-primary" disabled={!lines.length||lines.some(l=>!l.name.trim())} onClick={submit}>Find my picks</button><button className="btn btn-ghost" onClick={()=>setLines(null)}>Back to capture</button></>:
 <><section className="living-hero"><Scene name="table"/><h2>What looks good here?</h2><p className="sub">Frame one full menu page at a time. Add up to five.</p></section>
 <div className="grid2"><button className="btn btn-primary" disabled={pages.length===5} onClick={()=>camera.current?.click()}><Camera size={18}/>Scan menu</button><button className="btn btn-soft" disabled={pages.length===5} onClick={()=>upload.current?.click()}><ImagePlus size={18}/>Upload photo</button></div>
 <input ref={camera} type="file" accept="image/*" capture="environment" hidden onChange={e=>{void add(Array.from(e.target.files??[]));e.target.value=""}}/>
 <input ref={upload} type="file" accept="image/*" multiple hidden onChange={e=>{void add(Array.from(e.target.files??[]));e.target.value=""}}/>
 {pages.length>0 && <><b>{pages.length}/5 pages</b>{pages.map((p,i)=><div className="row" key={p.url}><img src={p.url} width="52" height="64" alt={`Menu page ${i+1}`}/><span>Page {i+1}</span><button disabled={!i} aria-label="Move page earlier" onClick={()=>{const next=[...pages];[next[i-1],next[i]]=[next[i],next[i-1]];setPages(next)}}><ArrowUp/></button><button aria-label="Remove page" onClick={()=>{URL.revokeObjectURL(p.url);urls.current.delete(p.url);setPages(pages.filter(x=>x!==p))}}><Trash2/></button></div>)}</>}
 <label className="field">Restaurant (optional)<input className="input" value={restaurant} onChange={e=>setRestaurant(e.target.value)}/></label>
 <button className="btn btn-ghost" onClick={()=>setTyping(!typing)}><TextCursorInput size={18}/>Type menu</button>
 {typing&&<label className="field">Menu text<textarea className="input" value={text} onChange={e=>setText(e.target.value)} placeholder="One dish per line"/></label>}
 <button className="btn btn-primary" disabled={!pages.length&&!text.trim()} onClick={submit}>Review menu</button></>}
 </main>;
}
