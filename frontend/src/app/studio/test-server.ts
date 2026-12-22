import {vi} from "vitest";
import {fake} from "./fake";
import {Shot} from "./studio";

export {newCut,pid} from "./fake";
/** Puts the stand-in engine behind fetch. */
export function server(shots:Shot[]){
  const db=fake(shots);
  vi.stubGlobal("fetch",vi.fn(async(url:string,o:{method?:string;body?:string|FormData}={})=>{
    await new Promise(r=>setTimeout(r,5));
    if(db.down)throw new TypeError("offline");
    const {status,data}=await db.answer(o.method||"GET",url,typeof o.body==="string"?JSON.parse(o.body):undefined);
    return {ok:status<400,status,statusText:"",json:async()=>structuredClone(data),text:async()=>String(data)};
  }));
  return db;
}
