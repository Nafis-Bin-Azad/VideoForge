import { execFile } from "node:child_process";
import { resolve } from "node:path";
import { promisify } from "node:util";
import { NextResponse } from "next/server";

const run=promisify(execFile);

export async function health(){
  let running=false;
  try{
    const response=await fetch("http://127.0.0.1:8003/api/health",{cache:"no-store",signal:AbortSignal.timeout(2000)});
    running=response.ok&&(await response.json()).status==="ok";
  }catch{}
  return NextResponse.json({running,port:8003});
}

export async function manage(req:Request, action:"start"|"stop"|"restart"){
  const origin=req.headers.get("origin");
  if(!origin||!["http://127.0.0.1:3000","http://localhost:3000"].includes(origin))
    return NextResponse.json({status:"denied"},{status:403});
  const cwd=resolve(process.cwd(),"..");
  try{
    await run(resolve(cwd,"backend/.venv/Scripts/python.exe"),[resolve(cwd,"scripts/windows/services.py"),"backend-"+action],{cwd,timeout:105000,windowsHide:true});
    return NextResponse.json({status:{start:"started",stop:"shutdown_ok",restart:"restarted"}[action],port:8003});
  }catch{
    return NextResponse.json({status:"error",message:"Cannot manage this process. Check the Windows launcher logs."},{status:409});
  }
}
