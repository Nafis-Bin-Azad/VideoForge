"use client";
import {Suspense,useCallback,useEffect,useRef,useState} from "react";
import {useSearchParams} from "next/navigation";
import {ApiError,Project,words} from "./studio";
import {Studio} from "./store";
import Home from "./home";
import Wizard from "./wizard";
import Workspace from "./workspace";
import Library from "./library";
import Settings from "./settings";
import Tools from "./tools";
import {Alert} from "./ui";
import "./studio.css";

const PLACES=new Set(["new","characters","settings","tools"]);

/** The address holds the open project (?p=id), so reload and the back button work. */
export default function ProductionStudio(){
  return <Suspense><Films/></Suspense>;
}
function Films(){
  const [place,setPlace]=useState<string>();
  const [studio,setStudio]=useState<Studio>();
  const [message,setMessage]=useState("");
  const begin=useRef("");
  const tell=useCallback((e:unknown)=>setMessage(words(e)),[]);
  useEffect(()=>{
    const read=()=>setPlace(new URLSearchParams(location.search).get("p")||"");
    window.addEventListener("popstate",read);
    return ()=>window.removeEventListener("popstate",read);
  },[]);
  const query=useSearchParams();
  useEffect(()=>setPlace(new URLSearchParams(location.search).get("p")||""),[query]);
  const go=useCallback((to:string)=>{setMessage("");history.pushState(null,"",to?"/studio?p="+to:"/studio");setPlace(to)},[]);
  useEffect(()=>{
    setStudio(undefined);
    if(!place||PLACES.has(place))return;
    let live=true,again:ReturnType<typeof setTimeout>;
    const load=()=>Studio.open(place).then(x=>{if(!live)return;setStudio(x);setMessage("");if(begin.current===place){begin.current="";x.attempt(x.run("produce"))}}).catch(e=>{
      if(!live)return;
      if(e instanceof ApiError&&e.status===404){go("");setMessage("That film was not found.");return}
      tell(e);
      again=setTimeout(load,4000);
    });
    void load();
    return ()=>{live=false;clearTimeout(again)};
  },[place,go,tell]);
  return <div className="vf">
    {message&&<Alert text={message} close={()=>setMessage("")}/>}
    {place===""&&<Home open={go} start={()=>go("new")} tell={tell}/>}
    {place==="new"&&<Wizard cancel={()=>go("")} tell={tell} created={(p:Project,start)=>{begin.current=start?p.id:"";go(p.id)}}/>}
    {place==="characters"&&<Library back={()=>go("")} tell={tell}/>}
    {place==="settings"&&<Settings back={()=>go("")} tell={tell}/>}
    {place==="tools"&&<Tools back={()=>go("")} tell={tell}/>}
    {place&&!PLACES.has(place)&&(studio?<Workspace key={place} studio={studio} home={()=>{void studio.flush();go("")}}/>:<p className="opening">Opening the film…</p>)}
  </div>;
}
