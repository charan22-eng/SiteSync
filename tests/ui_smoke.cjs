(function () {
"use strict";
const assert=require("node:assert/strict");
const {spawn}=require("node:child_process");
const {once}=require("node:events");
const {readFileSync,mkdtempSync,rmSync}=require("node:fs");
const path=require("node:path");
const os=require("node:os");
const vm=require("node:vm");
const test=require("node:test");
const root=path.resolve(__dirname,"..");

function element(){
  const listeners=new Map();
  return {innerHTML:"",textContent:"",dataset:{},attrs:{},hidden:true,classList:{toggle(){}},
    addEventListener(type,f){listeners.set(type,f);},
    emit(type,event){return listeners.get(type)?.(event);},
    setAttribute(k,v){this.attrs[k]=v;},
    getAttribute(k){return this.attrs[k];},
    focus(){},
    removeAttribute(k){delete this.attrs[k];}};
}
function fakeButton(data={},attributes=[]){
  return {textContent:"Action",dataset:data,hasAttribute:a=>attributes.includes(a),closest:()=>null};
}
async function until(fn, description){
  for(let i=0;i<200;i++){
    if(fn())return;
    await new Promise(resolve=>setTimeout(resolve,10));
  }
  assert.fail("Timed out: "+description);
}
async function preview(){
  const tmp=mkdtempSync(path.join(os.tmpdir(),"sitesync-ui-"));
  const run=spawn(process.env.PYTHON||"python",["run.py","--port","0","--db",path.join(tmp,"demo.db")],{cwd:root,stdio:["ignore","pipe","pipe"]});
  let url;
  try {
    const [stdout]=await Promise.race([
      once(run.stdout,"data"),
      once(run,"exit").then(code=>Promise.reject(Error("Python exited with "+code)))
    ]);
    url=String(stdout).match(/http:\/\/127\.0\.0\.1:\d+/)?.[0];
    assert.ok(url,"Local startup URL was printed");
  }catch(e){run.kill();rmSync(tmp,{recursive:true,force:true});throw e;}
  return {url,async close(){run.kill();await once(run,"exit").catch(()=>{});rmSync(tmp,{recursive:true,force:true});}};
}

test("frontend JS handlers work with the real local HTTP service",async()=>{
  const host=await preview();
  try{
    const E=new Map(),get=id=>{if(!E.has(id))E.set(id,element());return E.get(id);};
    const doc=element();doc.getElementById=get;doc.body=element();
    const nav=["schedule","review","imports","audit"].map(view=>Object.assign(element(),{dataset:{view}}));
    doc.querySelectorAll=()=>nav;
    const location = {hash:""};
    const web = Object.assign(element(), {
      location,
      history: {pushState(_state, _title, url){location.hash = new URL(url,host.url).hash;}},
      scrollTo(){},
    });
    const sandbox={
      document:doc,
      window:web,
      navigator:{onLine:true},
      URLSearchParams,
      fetch:(ref,options)=>fetch(host.url+ref,options),
      FormData:class {constructor(form){this.form=form;} [Symbol.iterator](){return Object.entries(this.form.testFields)[Symbol.iterator]();}},
      setTimeout,setInterval(){},console
    };
    vm.runInNewContext(readFileSync(path.join(root,"static","app.js"),"utf8"),sandbox,{filename:"app.js"});
    const work=get("workspace");
    await until(()=>work.innerHTML.includes("No baseline yet"),"empty schedule");
    const click=(data,attrs)=>doc.emit("click",{target:{closest:()=>fakeButton(data,attrs)}});
    await click({},["data-demo"]);
    assert.match(get("notice").textContent,/25 records/);
    assert.match(work.innerHTML,/CIV.110/);
    await click({view:"review"});
    assert.equal(location.hash,"#review");
    assert.match(work.innerHTML,/C-001/);
    assert.match(work.innerHTML,/E-032[\s\S]*?Needs review/);
    const q=await (await fetch(host.url+"/api/reports")).json();
    async function decide(ref,wbs,note="",action="approve"){
      const err={textContent:""};
      const target={dataset:{decision:String(q.reports.find(x=>x.reference===ref).id)},querySelector:()=>err,
        testFields:{reviewer:"JS Planner",wbs,note}};
      const submitter={value:action,textContent:"Submit"};
      await work.emit("submit",{target,submitter,preventDefault(){}});
      return err.textContent;
    }
    assert.equal(await decide("C-001","CIV.110"),"");
    assert.equal(await decide("C-002","CIV.110"),"");
    assert.match(await decide("E-032","ELE.320"),/Add a reason/);
    assert.equal(await decide("E-032","ELE.320","Confirm floor","reject"),"");
    await click({view:"schedule"});
    assert.match(work.innerHTML,/Finished 1d late/);
    assert.match(work.innerHTML,/View \(2\)/);
    work.emit("change",{target:{id:"as-of",value:"2026-12-06"}});
    await until(()=>work.innerHTML.includes("Actual: 65%"),"past snapshot");
    const file=await (await fetch(host.url+"/export/approved.csv?as_of=2026-12-06")).text();
    assert.match(file,/C-001/);assert.doesNotMatch(file,/C-002/);
    await click({view:"imports"});
    assert.match(work.innerHTML,/120|Completion must be a number/);
    await click({view:"audit"});
    assert.match(work.innerHTML,/JS Planner/);
    assert.match(work.innerHTML,/Confirm floor/);
  }finally{await host.close();}
});
})();
