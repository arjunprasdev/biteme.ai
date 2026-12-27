import { useState } from "react";
import { motion } from "framer-motion";
import { useQueryClient } from "@tanstack/react-query";
import { DishToken, SourceBadge } from "../design-system/Food";
import { Sheet, useToast } from "./ui";
import { api } from "../lib/api";
import type { Envelope, RecoItem } from "../lib/types";
import { kcal } from "../lib/format";

export function RecoCard({item, onOpen}: {item:RecoItem;onOpen:()=>void}) {
  return <motion.article layout className={"reco "+item.tier}><div className="row"><DishToken dish={item}/>
    <div><span className="eyebrow">{item.tier}</span><h4>{item.name}</h4><SourceBadge source={item.provenance}/></div></div>
    <p className="sub">{item.reasons[0]}</p><div className="row between"><small>{kcal(item.nutrition.kcal)} kcal · {Math.round(item.nutrition.protein_g)} g protein</small>
    <button className="text-link" onClick={onOpen}>Dish details</button></div></motion.article>;
}

export default function EnvelopeView({env, compact=false,onLogged,onChoose}: {env:Envelope;compact?:boolean;onLogged?:()=>void;onChoose?:(item:RecoItem)=>Promise<void>}) {
  const [detail,setDetail]=useState<RecoItem|null>(null);
  const [compare,setCompare]=useState(false);
  const [selection,setSelection]=useState<string[]>([]);
  const [chosen,setChosen]=useState("");
  const [busy,setBusy]=useState(false);
  const qc=useQueryClient(), toast=useToast();
  const items=[...env.tiers.best,...env.tiers.better,...env.tiers.good];
  async function choose(item:RecoItem) {
    if (!onChoose && (!env.followup || !item.id)) return;
    setBusy(true);
    try { if (onChoose) await onChoose(item); else await api.choose(env.followup!.reminder_id,item.id!); setChosen(item.name); setDetail(null);
      await qc.invalidateQueries({queryKey:["today"]}); onLogged?.();
    } catch(e) { toast((e as Error).message); } finally {setBusy(false);}
  }
  return <div className="stack">
    {!compact && <><h2>{env.headline}</h2><p className="sub">{env.summary}</p></>}
    {chosen && <p role="status" className="insight win">Chosen: {chosen}. Nothing logged yet. Confirm what you ate from Home.</p>}
    {items.length>1 && <button className="btn btn-soft" onClick={()=>{setCompare(true);setSelection(items.slice(0,2).map(i=>i.id??i.name))}}>Compare dishes</button>}
    {!items.length && <p>No suitable dishes found. Try another menu or ingredient.</p>}
    {(compact?items.slice(0,1):items).map(item=><RecoCard key={item.id??item.name} item={item} onOpen={()=>setDetail(item)}/>)}
    {!!env.excluded.length && <details><summary>Not for you ({env.excluded.length})</summary>{env.excluded.map(x=><p key={x.name}>{x.name} · {x.reason}</p>)}</details>}
    <Sheet open={!!detail} onClose={()=>setDetail(null)} label="Dish details">{detail && <div className="stack">
      <div className="row"><DishToken dish={detail}/><div><span className="eyebrow">{detail.tier} choice</span><h2>{detail.name}</h2></div></div>
      <p>{detail.serving_desc||"Per serving"} · <SourceBadge source={detail.provenance}/></p>
      <p>{kcal(detail.nutrition.kcal)} kcal · {detail.nutrition.protein_g} g protein · {detail.nutrition.carbs_g} g carbs · {detail.nutrition.fat_g} g fat · {detail.nutrition.fibre_g} g fibre</p>
      {detail.provenance==="indb"&&detail.matched_name&&<p>Matched to INDB: {detail.matched_name}</p>}
      {detail.price!=null&&<p>Menu price: ₹{detail.price}</p>}<h3>Why this pick</h3>{detail.reasons.map(r=><p key={r}>{r}</p>)}
      {detail.tweaks.length>0 && <details><summary>Customise my order</summary>{detail.tweaks.map(t=><p key={t}>{t}</p>)}</details>}
      {(env.followup || onChoose) && <button className="btn btn-primary" disabled={busy} onClick={()=>choose(detail)}>I'll have this</button>}
      <button className="btn btn-ghost" onClick={()=>setDetail(null)}>Close</button></div>}</Sheet>
    <Sheet open={compare} onClose={()=>setCompare(false)} label="Compare dishes"><div className="stack"><h2>Compare dishes</h2>
      <div className="chips">{items.map(i=>{const id=i.id??i.name;return <button key={id} className="chip" aria-pressed={selection.includes(id)} disabled={!selection.includes(id)&&selection.length>=3} onClick={()=>setSelection(selection.includes(id)?selection.filter(v=>v!==id):[...selection,id])}>{i.name}</button>})}</div>
      <div className="comparison">{items.filter(i=>selection.includes(i.id??i.name)).map(i=><section key={i.name} className="stack"><DishToken dish={i}/><b>{i.name}</b><SourceBadge source={i.provenance}/><span>{i.serving_desc||"Per serving"}</span><span>{kcal(i.nutrition.kcal)} kcal</span><span>{i.nutrition.protein_g} g protein</span><p className="sub">{i.reasons[0]}</p></section>)}</div>
      <button className="btn btn-soft" onClick={()=>setCompare(false)}>Done</button></div></Sheet>
    {env.disclaimers.map(d=><small className="muted" key={d}>{d}</small>)}
  </div>;
}
