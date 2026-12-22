import {afterEach,beforeEach,describe,expect,it,vi} from "vitest";
import {applyPatch,rebase,Studio} from "./store";
import {cloudText,person,Shot,shot,thing} from "./studio";
import {newCut,pid,server} from "./test-server";

let closing:(()=>void)[]=[];
async function start(shots:Shot[]){
  const db=server(shots),studio=await Studio.open(pid);
  closing.push(studio.subscribe(()=>{}));
  return {db,studio,see:(i=0)=>studio.snapshot().cut.shots[i]};
}
beforeEach(()=>{closing=[]});
afterEach(()=>{closing.forEach(f=>f());vi.unstubAllGlobals();vi.restoreAllMocks()});

describe("studio store",()=>{
  it("shows the finished job's results before saying it is done",async()=>{
    const {db,studio,see}=await start([shot("one")]);
    await studio.run("images");
    db.cut.shots[0].visual="c".repeat(32)+".png";db.rev=2;
    db.job={...db.job!,revision:2,status:"completed",result:"f".repeat(32)};
    let early=false;
    closing.push(studio.subscribe(()=>{const v=studio.snapshot();if(v.job?.status==="completed"&&!v.cut.shots[0].visual)early=true}));
    await studio.tick();
    expect(early).toBe(false);
    expect(see().visual).toMatch(/^c/);
    expect(studio.snapshot().film).toBe("f".repeat(32));
    expect(studio.snapshot().project.revision).toBe(2);
  });
  it("shows pictures while a job runs and keeps text typed meanwhile",async()=>{
    const {db,studio,see}=await start([shot("one"),shot("two")]);
    await studio.run("images");
    studio.change(see(0).id,{prompt:"typed"});
    db.cut.shots[1].visual="c".repeat(32)+".png";db.rev=5;db.job={...db.job!,revision:5,progress:50};
    await studio.tick();
    expect([see(0).prompt,see(1).visual[0],studio.snapshot().working]).toEqual(["typed","c",true]);
    await studio.flush();
    expect(db.cut.shots.map(s=>[s.prompt,s.visual.slice(0,1)])).toEqual([["typed",""],["","c"]]);
    expect(db.calls.some(c=>c.startsWith("PUT"))).toBe(false);
  });
  it("applies an upload to the shot as it is when the upload ends",async()=>{
    const {db,studio,see}=await start([shot("one",{visual:"d".repeat(32)+".png"})]);
    db.delay=60;
    const work=studio.picture(see().id,new File(["x"],"a.png"));
    studio.change(see().id,{prompt:"typed during upload"});
    await studio.flush();
    await work;await studio.flush();
    expect(db.cut.shots[0]).toMatchObject({prompt:"typed during upload",visual:"b".repeat(32)+".png",takes:["d".repeat(32)+".png"]});
  });
  it("sends an unlock on its own before the next edit",async()=>{
    const {db,studio,see}=await start([shot("one",{approved:true})]);
    studio.change(see().id,{prompt:"ignored while locked"});
    studio.change(see().id,{approved:false});
    studio.change(see().id,{prompt:"new"});
    expect(await studio.flush()).toBe(true);
    expect(db.cut.shots[0]).toMatchObject({approved:false,prompt:"new"});
    expect(studio.snapshot().notice).toBeUndefined();
  });
  it("keeps edits while the engine is away",async()=>{
    const {db,studio,see}=await start([shot("one")]);
    db.down=true;
    studio.change(see().id,{prompt:"offline text"});
    expect(await studio.flush()).toBe(false);
    expect(studio.snapshot()).toMatchObject({offline:true,dirty:true});
    expect(see().prompt).toBe("offline text");
    db.down=false;
    expect(await studio.flush()).toBe(true);
    expect(db.cut.shots[0].prompt).toBe("offline text");
    expect(studio.snapshot().offline).toBe(false);
  });
  it("saves the good edits when one is refused, and keeps showing the refused one",async()=>{
    const {db,studio,see}=await start([shot("one"),shot("two")]);
    studio.change(see(0).id,{duration:5000});
    studio.change(see(1).id,{prompt:"fine"});
    expect(await studio.flush()).toBe(false);
    expect(db.cut.shots[1].prompt).toBe("fine");
    expect(studio.snapshot().refused).toBe(1);
    expect(see(0).duration).toBe(5000);
    studio.change(see(0).id,{duration:5});
    expect(await studio.flush()).toBe(true);
    expect(db.cut.shots[0].duration).toBe(5);
  });
  it("retries a structural change on the newest version",async()=>{
    const {db,studio}=await start([shot("one"),shot("two")]);
    db.cut.shots[0].visual="c".repeat(32)+".png";db.rev=9;
    studio.restructure(c=>({...c,shots:[...c.shots].reverse()}));
    expect(await studio.flush()).toBe(true);
    expect(db.cut.shots.map(s=>s.line)).toEqual(["two","one"]);
    expect(db.cut.shots[1].visual).toMatch(/^c/);
  });
  it("refuses structural changes during a job",async()=>{
    const {db,studio}=await start([shot("one")]);
    await studio.run("images");
    expect(studio.restructure(c=>({...c,shots:[]}))).toBe(false);
    expect(db.cut.shots).toHaveLength(1);
    expect(studio.snapshot().notice?.text).toMatch(/current job/);
  });
  it("undoes and redoes without touching newer media",async()=>{
    const {db,studio,see}=await start([shot("one"),shot("two")]);
    studio.change(see(0).id,{prompt:"a"});studio.change(see(0).id,{prompt:"ab"});
    await studio.flush();
    db.cut.shots[0].visual="c".repeat(32)+".png";db.rev++;
    await studio.refresh();
    studio.travel(true);await studio.flush();
    expect(db.cut.shots[0]).toMatchObject({prompt:"",visual:"c".repeat(32)+".png"});
    studio.travel(false);await studio.flush();
    expect(db.cut.shots[0].prompt).toBe("ab");
    const gone=see(1).id;
    studio.restructure(c=>({...c,shots:c.shots.filter(s=>s.id!==gone)}));await studio.flush();
    expect(db.cut.shots).toHaveLength(1);
    studio.travel(true);await studio.flush();
    expect(db.cut.shots.map(s=>s.line)).toEqual(["one","two"]);
  });
  it("undoes a split back to one shot",()=>{
    const a=shot("one two",{duration:4,visual:"x"});
    const from=newCut([a]),to=newCut([{...a,line:"one",duration:2},shot("two")]);
    const op=rebase(to,from,{...to,shots:to.shots.map((s,i)=>i?s:{...s,visual:"newer"})});
    expect(op.build!({...to,shots:to.shots.map((s,i)=>i?s:{...s,visual:"newer"})}).shots).toEqual([{...a,visual:"newer"}]);
  });
  it("saves character edits without touching a design that finished meanwhile",async()=>{
    const {db,studio}=await start([shot("one")]);
    const who=(id:string)=>person(id,{id}),cast=()=>studio.snapshot().cut.cast;
    const seen=()=>db.cut.cast.map(c=>[c.sheet,c.look]);
    db.cut.cast=[who("a"),who("b")];db.rev=2;await studio.refresh();
    studio.patch({people:{b:{look:"red hat"}}});
    db.cut.cast[0].sheet="a.png";db.rev=3;await studio.refresh();
    expect(cast().map(c=>[c.sheet,c.look])).toEqual([["a.png",""],["","red hat"]]);
    await studio.flush();
    expect(seen()).toEqual([["a.png",""],["","red hat"]]);
    db.cut.cast[1].sheet="b.png";db.rev++;await studio.refresh();
    studio.travel(true);await studio.flush();
    expect(seen()).toEqual([["a.png",""],["b.png",""]]);
    // Adding someone from a page that has not seen the newest design keeps it too, and so does undo.
    studio.edit({cast:[...cast().map(c=>({...c,sheet:""})),who("c")]});await studio.flush();
    expect(db.cut.cast.map(c=>c.sheet)).toEqual(["a.png","b.png",""]);
    studio.travel(true);await studio.flush();
    expect(db.cut.cast.map(c=>c.id)).toEqual(["a","b"]);
    studio.edit({cast:[]});await studio.flush();studio.travel(true);await studio.flush();
    expect(db.cut.cast.map(c=>c.sheet)).toEqual(["a.png","b.png"]);
    // Undoing "Use my picture" does take the picture away.
    studio.patch({people:{a:{sheet:""}}});await studio.flush();
    studio.patch({people:{a:{sheet:"mine.png"}}});await studio.flush();
    studio.travel(true);await studio.flush();
    expect(db.cut.cast[0].sheet).toBe("");
  });
  it("keeps the other character edits when one is refused",async()=>{
    const {db,studio}=await start([shot("one")]);
    db.cut.cast=["a","b"].map(id=>person(id,{id}));db.rev=2;await studio.refresh();
    studio.patch({people:{a:{name:""}}});studio.patch({people:{b:{look:"red"},gone:{look:"x"}}});studio.edit({title:"New"});
    expect(await studio.flush()).toBe(false);
    expect([db.cut.title,db.cut.cast[0].name,db.cut.cast[1].look,studio.snapshot().refused]).toEqual(["New","a","red",1]);
    studio.patch({people:{a:{name:"Ann"}}});
    expect(await studio.flush()).toBe(true);
    expect(db.cut.cast[0].name).toBe("Ann");
  });
  it("keeps what an agent wrote into the same settings a moment ago",async()=>{
    const {db,studio}=await start([shot("one")]);
    db.cut.elements=[{...thing("place","Cave"),id:"c"}];db.rev++;await studio.refresh();
    // Nothing is running, so this page has not heard of these changes yet.
    db.cut.publish={...db.cut.publish,description:"By the agent",tags:["fire"]};db.cut.elements[0].look="Dark";db.rev++;
    studio.part("publish",{title:"Mine"});studio.thing("c",{name:"The cave"});
    expect(await studio.flush()).toBe(true);
    expect(db.cut.publish).toMatchObject({title:"Mine",description:"By the agent",tags:["fire"]});
    expect(db.cut.elements[0]).toMatchObject({name:"The cave",look:"Dark"});
  });
  it("takes the picture of a place away when it is undone",async()=>{
    const {db,studio}=await start([shot("one")]);
    db.cut.elements=[{...thing("place","Cave"),id:"c"}];db.rev++;await studio.refresh();
    studio.thing("c",{sheet:"mine.png"});await studio.flush();
    studio.travel(true);await studio.flush();
    expect(db.cut.elements[0].sheet).toBe("");
  });
  it("saves later settings although an earlier one was refused",async()=>{
    const {db,studio}=await start([shot("one")]),seen=()=>studio.snapshot();
    studio.edit({title:"New",delivery:"x".repeat(301)});
    expect(await studio.flush()).toBe(false);
    expect([db.cut.title,db.cut.delivery,seen().refused]).toEqual(["New","",1]);
    studio.edit({audience:"Children"});await studio.flush();
    expect(db.cut.audience).toBe("Children");
    studio.dropRefused();
    expect([seen().cut.title,seen().cut.audience,seen().cut.delivery]).toEqual(["New","Children",""]);
  });
  it("says so when an assistant's result could not be added",async()=>{
    const {db,studio,see}=await start([shot("one")]);
    studio.change(see().id,{duration:5000});
    await expect(studio.accepted({shots:[]})).rejects.toThrow(/was not added.*too long/);
    expect(db.calls.some(c=>c.includes("handoff"))).toBe(false);
  });
  it("drops the recording when the words change, as the server does",()=>{
    const a=shot("one",{audio:"x.wav"});
    expect(applyPatch(newCut([a]),{shots:{[a.id]:{line:"two"}}}).shots[0].audio).toBe("");
    expect(applyPatch(newCut([a]),{shots:{[a.id]:{prompt:"two"}}}).shots[0].audio).toBe("x.wav");
  });
  it("shows the cloud text exactly as the backend builds it",()=>{
    const s=shot("line");
    expect(cloudText({...newCut([s]),style:"ink",bible:""},s)).toBe("ink\nline");
  });
});
