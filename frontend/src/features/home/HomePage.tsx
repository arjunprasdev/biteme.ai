import { useQuery,useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ArrowUpRight,Sprout } from "lucide-react";
import { Brand,Sheet,useToast } from "../../components/ui";
import EnvelopeView from "../../components/Envelope";
import { DishToken,SourceBadge } from "../../design-system/Food";
import { api } from "../../lib/api";
import { greeting,kcal } from "../../lib/format";
import type { RecoItem } from "../../lib/types";
export default function HomePage(){
 const today=useQuery({queryKey:["today"],queryFn:api.today}), me=useQuery({queryKey:["me"],queryFn:api.me});
 const t=today.data, next=useQuery({queryKey:["next",t?.date,t?.current_slot,t?.consumed,me.data?.goal?.id,me.data?.profile],queryFn:api.nextMeal,enabled:!!t});
 const env=next.data,pick=env&&[...env.tiers.best,...env.tiers.better,...env.tiers.good][0];
 const [options,setOptions]=useState(false),[busy,setBusy]=useState(false);
 const qc=useQueryClient(),toast=useToast();
 async function choose(it:RecoItem){if(!it.food_id)throw Error("This suggestion has no reference item.");await api.chooseHome(it.food_id);await qc.invalidateQueries({queryKey:["today"]})}
 return <main className="stack"><header className="topbar"><Brand/><Link to="/me" className="icon-btn" aria-label="My profile">{(me.data?.profile?.display_name||"Me").slice(0,1).toUpperCase()}</Link></header>
 <section className="living-hero stack"><div className="eyebrow">{greeting(t?.current_slot)}{me.data?.profile?.display_name?", "+me.data.profile.display_name:""}</div><h1>What should I eat next?</h1>
 {pick?<><div className="row spread"><DishToken dish={pick}/><div><span className="eyebrow">For {t?.current_slot}</span><h2>{pick.name}</h2><SourceBadge source={pick.provenance}/></div></div>
 <p>{pick.reasons[0]}</p><div className="chips"><button className="btn btn-primary" disabled={busy} onClick={async()=>{setBusy(true);try{await choose(pick);toast("Choice saved. Confirm after your meal.")}catch(e){toast((e as Error).message)}finally{setBusy(false)}}}>I'll have this</button><button className="btn btn-soft" onClick={()=>setOptions(true)}>See options</button></div></>:
 next.isError||today.isError?<button className="btn btn-soft" onClick={()=>{void today.refetch();void next.refetch()}}>Retry suggestions</button>:next.isPending?<div className="shimmer" style={{height:64}}/>:<p>No suitable picks yet. Try a menu or tell me what's in your kitchen.</p>}</section>
 {t?.pending_followups.map(r=><Link key={r.id} className="followup-card" to={`/today?log=${r.id}`}><div><b>{r.chosen_name?"Pending confirmation":"Meal follow-up"}</b><p>{r.chosen_name||r.title}</p></div><ArrowUpRight/></Link>)}
 <div className="grid2"><Link className="action-card action-out" to="/scan"><img className="place-preview" alt="" width="360" height="260" src="/illustrations/table-1x.webp"/><div><h3>Eating out</h3><p>Find a pick on the menu</p></div></Link><Link className="action-card action-home" to="/cook"><img className="place-preview" alt="" width="360" height="260" src="/illustrations/welcome-1x.webp"/><div><h3>Cook at home</h3><p>Start with your pantry</p></div></Link></div>
 {t&&<><section className="spread"><h2>Today, so far</h2><p className="sub">{kcal(t.consumed.kcal)} kcal · {Math.round(t.consumed.protein_g)} g protein from confirmed meals</p><Link className="text-link" to="/today">Daily nutrition</Link></section>
 <Link className="row spread" to="/habits"><Sprout/><div><h3>Habit Garden</h3><p className="sub">{t.habit.insights[0]?.text||"Your confirmed meals help your garden grow."}</p></div></Link></>}
 <Sheet open={options} onClose={()=>setOptions(false)} label="Meal options">{env&&<EnvelopeView env={env} onChoose={choose}/>}<button className="btn btn-ghost" onClick={()=>setOptions(false)}>Close options</button></Sheet>
 </main>
}
