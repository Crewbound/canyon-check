'use strict';
// Works out when to leave home to reach a resort by a chosen time. Pure sums: no page, network or clock.
// Times are minutes after Utah midnight; below zero means the evening before.
var Planner=(()=>{
// Every guessed number lives here. Saved mornings take over from the delay and cushion guesses as they build up.
const START={
 // Minutes lost to traffic by the time you set off from the starting point: [time, minutes], straight lines between.
 // Little's busy peak comes from UDOT's canyon study (2018: 40 to 45 min at the winter peak, about 21 in light traffic).
 // The rest is judgment: the shape follows UDOT's 7 to 10am peak and two holiday mornings of car counts.
 delay:{
  210:{busy:[[330,0],[360,1],[390,5],[420,11],[450,17],[480,22],[510,24],[540,22],[570,17],[600,10],[630,6],[660,4],[780,0]],
   quiet:[[360,0],[390,1],[420,2],[450,4],[480,6],[510,6],[540,5],[570,3],[600,2],[660,1],[780,0]]},
  190:{busy:[[330,0],[360,1],[390,5],[420,10],[450,14],[480,14],[510,12],[540,9],[570,7],[600,5],[660,3],[780,0]],
   quiet:[[360,0],[390,1],[420,2],[450,3],[480,4],[510,3],[540,2],[600,1],[780,0]]}},
 // Snow that matters, in inches: overnight snow counts for less because plows get to it, and less again when warm.
 overnight:.5,falling:1,warm:36,warmShare:.5,
 snowy:.25,heavy:3.5, // inches, counted that way, that make a day 'snow' or 'heavy'
 // How much snow slows the empty-road drive, and how much it lengthens the queue: [inches, share added].
 // Slowing is from a Salt Lake City street study (13% slower in light snow, 25 to 30% in heavy). The queue is judgment.
 slower:[[0,0],[1,.15],[3.5,.4]],queue:[[0,0],[1,.25],[3.5,1]],
 // Minutes added for poor visibility (miles), and for gusts (mph) that can blow snow around.
 vis:1,visAdd:4,gust:35,gustAdd:3,
 // Slow-morning cushion: a flat part, plus shares of the traffic and weather guesses, plus extra with no forecast.
 cushion:4,cushionTraffic:.35,cushionWeather:.5,cushionUnknown:4,
 cushionMin:3,spreadDays:5,slow:.8, // from this many days, the cushion is this percentile of them, but never under the minimum
 blend:3,enough:8, // n days count for n/(n+blend); this many make a guess 'saved', or let similar weather stand alone
 near:20,live:90, // how close a reading must be, and how long live traffic still tells us something
 tossup:2};

const num=x=>typeof x==='number'&&isFinite(x)?x:null;
const clamp=(x,a,b)=>Math.min(b,Math.max(a,x));
const tenth=x=>x==null?null:Math.round(x*10)/10;
const label=(k,dest)=>`${k==='W'?'6200 S':'9000 S'} to ${dest}`;
function line(points,x){let a=points[0];for(const b of points){if(x<=b[0])return b===a||x<=a[0]?a[1]:a[1]+(b[1]-a[1])*(x-a[0])/(b[0]-a[0]);a=b}return a[1]}
function quantile(list,q){const v=[...list].sort((a,b)=>a-b),i=(v.length-1)*q,a=Math.floor(i);return v[a]+((v[a+1]??v[a])-v[a])*(i-a)}

/** Inches between two times. Gaps in the forecast get the average of the rest; null if there is none. */
function inches(blocks,from,to){let sum=0,covered=0;
 for(const b of blocks){const part=Math.min(b.to,to)-Math.max(b.from,from);if(part>0&&num(b.snow)!=null){sum+=b.snow*part/(b.to-b.from);covered+=part}}
 return covered?sum*(to-from)/covered:null}

/** The forecast that matters for arriving at this time: snow overnight, and the 3 hours before arrival. */
function weather(data,day,canyon,arrive){
 const f=data.weather?.[day]?.[canyon],old=data.snow?.[day]?.[canyon],from=arrive-180,dawn=num(old?.split)??300;
 const blocks=(f?.blocks||[]).filter(b=>b&&num(b.from)!=null&&b.to>b.from);
 const worst=(key,pick)=>{const v=blocks.filter(b=>b.from<arrive&&b.to>from).map(b=>num(b[key])).filter(x=>x!=null);return v.length?pick(...v):null};
 const overnight=num(old?.night)??inches(blocks,0,dawn),start=Math.max(from,dawn);
 // Snow before dawn is already in the overnight figure.
 const snow=arrive<=dawn?(overnight==null?null:0):inches(blocks,start,arrive)??inches([{from:dawn,to:dawn+720,snow:old?.day}],start,arrive);
 const total=depth({overnight,snow}),known=overnight!=null&&snow!=null;
 const kind=total>=START.heavy?'heavy':total>=START.snowy?'snow':known?'dry':'unknown';
 return{kind,snow:tenth(snow),overnight:tenth(overnight),temp:worst('temp',Math.min),gust:worst('gust',Math.max),vis:worst('vis',Math.min),advisory:f?.advisory??null,at:f?.at??old?.at??null}}

const depth=w=>(w.overnight||0)*START.overnight+(w.snow||0)*START.falling;

/** Starter guess at the minutes this weather adds, given the empty-road drive and the usual traffic delay. */
function weatherCost(w,free,traffic){const d=depth(w)*(w.temp!=null&&w.temp>=START.warm?START.warmShare:1);
 let add=free*line(START.slower,d)+traffic*line(START.queue,d);
 if(w.vis!=null&&w.vis<START.vis)add+=START.visAdd;
 if(w.gust>=START.gust&&(w.kind==='snow'||w.kind==='heavy'))add+=START.gustAdd;
 return add}

/** One day's drive time for setting off at s, between its 15-minute readings. Null if none is near or the road was closed. */
function reading(times,s){let lo,hi,near;
 for(let m=Math.ceil((s-START.near)/15)*15;m<=s+START.near;m+=15){const v=num(times[m]);if(v==null)continue;
  if(!near||Math.abs(m-s)<Math.abs(near[0]-s))near=[m,v];
  if(v>=0){if(m<=s)lo=[m,v];if(m>=s)hi??=[m,v]}}
 if(!near||near[1]<0)return null;
 return lo&&hi?line([lo,hi],s):(lo||hi)[1]}

/** Drive-time estimates for one approach on one day, using only the days before it. Null with nothing to go on. */
function model({data,day,canyon,name,arrive,free,isBusy,wx}){
 const before=Object.keys(data.times||{}).filter(d=>d<day&&data.times[d]?.[name]);
 if(!(num(free)>0)){const all=before.flatMap(d=>Object.values(data.times[d][name]).filter(v=>num(v)!=null&&v>=0));if(!all.length)return null;free=Math.min(...all)}
 const busy=isBusy(day),w=wx(day,arrive),curve=START.delay[canyon][busy?'busy':'quiet'];
 const past=before.filter(d=>isBusy(d)===busy).map(d=>{const pw=wx(d,arrive);return{times:data.times[d][name],kind:pw.kind,w:pw}});
 return{free,
  closedDays:past.filter(p=>Object.entries(p.times).some(([m,v])=>m>=300&&m<720&&v<0)).length,
  at(s){
   const traffic=line(curve,s),cost=x=>weatherCost(x,free,traffic),add=cost(w),start=free+traffic+add;
   let days=past.map(p=>({...p,v:reading(p.times,s)})).filter(p=>p.v!=null);
   const alike=w.kind==='unknown'?[]:days.filter(p=>p.kind===w.kind),similar=alike.length>=START.enough;
   if(similar)days=alike;
   // Swap each day's weather for this day's, so snow is counted once. Taking snow off can't beat an empty road.
   const v=days.map(p=>Math.max(p.v+add-cost(p.w),Math.min(p.v,free))),n=v.length,mid=n?quantile(v,.5):start;
   const drive=start+(mid-start)*n/(n+START.blend);
   const spread=n>=START.spreadDays?Math.max(START.cushionMin,quantile(v,START.slow)-mid):START.cushion+traffic*START.cushionTraffic;
   // Days of similar weather already show how much it varies. Otherwise allow for the forecast being wrong.
   return{drive,n,add,cushion:spread+(similar?0:add*START.cushionWeather)+(w.kind==='unknown'?START.cushionUnknown:0)}}}}

/** Latest minute to set off and still arrive in time. Searching back from the arrival copes with queues that build or clear. */
function latestStart(arrive,drive){for(let s=Math.floor(arrive);s>=arrive-600;s--)if(s+drive(s)<=arrive)return s;return null}

const remember=(data,canyon)=>{const seen=new Map();return(day,arrive)=>{const key=day+arrive;if(!seen.has(key))seen.set(key,weather(data,day,canyon,arrive));return seen.get(key)}};

function plan({data,day,canyon,dest,arrive,access,free,isBusy,live,nowMin}){
 data=data||{};const wx=remember(data,canyon),options=[];
 for(const k of['W','S']){
  const M=model({data,day,canyon,name:label(k,dest),arrive,free:free?.[k],isBusy,wx});if(!M)continue;
  const now=num(nowMin),L=now==null?null:num(live?.[k]),closedNow=L!=null&&L<0,gap=L==null||closedNow?0:L-M.at(now).drive;
  // Carry today's difference from a usual morning forward, fading to nothing 90 minutes out.
  const fade=s=>L==null||closedNow?0:clamp(1-Math.abs(s-now)/START.live,0,1);
  const typical=s=>Math.max(M.at(s).drive+gap*fade(s),Math.min(M.free,gap?L:M.free));
  const slow=s=>typical(s)+M.at(s).cushion*(1-fade(s)/2);
  const s=latestStart(arrive,typical),start=latestStart(arrive,slow);if(s==null||start==null)continue;
  const drive=typical(s),home=num(access?.[k]),n=M.at(start).n;
  // Rounding down is safe: cars don't overtake in a queue, so leaving a little earlier never gets you there later.
  const leave=home==null?null:Math.floor((start-home)/5)*5;
  options.push({k,leave,latest:home==null?null:Math.floor(s-home),reachStart:start,drive:Math.round(drive),
   driveSlow:Math.round(Math.max(drive,slow(start))),snowAdd:Math.round(clamp(M.at(s).add,0,Math.max(0,drive-M.free))),
   basis:n>=START.enough?'saved':n?'mixed':'starter',n,closedDays:M.closedDays,late:leave!=null&&now!=null&&now>leave,closedNow,
   raw:home==null?null:start-home})}
 // Leave out an approach that's closed now, unless they all are.
 const open=options.filter(o=>!o.closedNow),use=open.length?open:options,ready=use.length>0&&use.every(o=>o.raw!=null);
 const[a,b]=ready?[...use].sort((x,y)=>y.raw-x.raw||y.latest-x.latest):[];
 const tossup=!!b&&a.raw-b.raw<START.tossup;
 for(const o of options)delete o.raw;
 return{weather:wx(day,arrive),best:a?a.k:null,tossup,options}}

/** How far off the typical drive was, 6 to 11am, predicting each saved day from earlier comparable days only. */
function accuracy({data,canyon,dest,free,isBusy}){
 data=data||{};const wx=remember(data,canyon),days=[];let worst=0;
 for(const day of Object.keys(data.times||{}).sort()){const off=[];
  for(const k of['W','S']){const name=label(k,dest),times=data.times[day]?.[name];if(!times)continue;
   for(let m=360;m<=660;m+=15){const real=num(times[m]);if(real==null||real<0)continue;
    const guess=model({data,day,canyon,name,arrive:m+30,free:free?.[k],isBusy,wx})?.at(m);
    if(guess?.n)off.push(Math.abs(guess.drive-real))}}
  if(off.length){days.push(off.reduce((a,b)=>a+b)/off.length);worst=Math.max(worst,...off)}}
 return days.length?{days:days.length,typical:Math.round(quantile(days,.5)),worst:Math.round(worst)}:null}

return{START,plan,accuracy}})();
if(typeof module!=='undefined')module.exports=Planner;
