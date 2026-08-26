import type { Feature, GeoJsonObject, Geometry, Position } from "geojson";

type Props=Record<string,unknown>; type Feeder={id?:string;source_node?:string};
type Network=GeoJsonObject&{feeders?:Feeder[]}; type Options={feederId?:string;feederIds?:string[]};
type Table={columns:string[];rows:string[][]};
const clean=(v:unknown,d="")=>String(v??d).replace(/[\r\n]/g," ").trim();
const num=(v:unknown,d=0)=>Number.isFinite(Number(v))?String(Number(v)):String(d);
const off=(p:Props)=>p.in_service===false||p.in_service==="false"?"1":"0";
const sid=(p:string,n:number)=>`${p}_${String(n+1).padStart(6,"0")}`;
const shortLabel=(id:string)=>id.replace(/^BUS_/,"B_").replace(/^LNE_/,"L_").replace(/^TR2_/,"T_").replace(/^LOD_/,"LD_").replace(/^XNT_/,"X_").replace(/^GEN_/,"G_").replace(/^SHN_/,"Q_").replace(/^COU_/,"S_").replace(/_0+(?=\d)/g,"_");
const foreignName=(value:unknown)=>clean(value).slice(0,20);
const cell=(v:unknown)=>{const s=String(v??"");return /[;"\r\n]|^\s|\s$/.test(s)?`"${s.replace(/"/g,'""')}"`:s};
const feats=(d:GeoJsonObject):Feature<Geometry>[]=>d.type==="FeatureCollection"?d.features as Feature<Geometry>[]:d.type==="Feature"?[d as Feature<Geometry>]:[];
const rawId=(f:Feature<Geometry>,d:string)=>clean(f.properties?.id||f.id,d);
const xy=(f:Feature<Geometry>):Position=>f.geometry?.type==="Point"?f.geometry.coordinates:[0,0];
const render=(n:string,t:Table)=>[`$$${n};${t.columns.join(";")}`,...t.rows.map(r=>`  ${r.map(cell).join(";")}`),""].join("\r\n");

/** Verificación integral de IDs, jerarquía, tipos y cubículos antes de descargar. */
export function validateDgsModel(tables:Map<string,Table>){
  const errors:string[]=[],ids=new Map<string,string>();
  for(const [name,t] of tables)if(name!=="General")for(const row of t.rows){
    if(!row[0])errors.push(`${name}: objeto sin ID`);
    else if(ids.has(row[0]))errors.push(`ID duplicado ${row[0]}`);
    else ids.set(row[0],name);
  }
  if(tables.get("General")?.rows.filter(r=>r[1]==="Version"&&/^\d+\.\d+$/.test(r[2])).length!==1)errors.push("General debe contener una versión DGS válida");
  if(!tables.get("ElmNet")?.rows.length)errors.push("Falta ElmNet");
  for(const [name,t] of tables){
    const fold=t.columns.indexOf("fold_id(p)"),typ=t.columns.indexOf("typ_id(p)"),dataObj=t.columns.indexOf("pDataObj(p)"),dataFolder=t.columns.indexOf("pDataFolder(p)");
    for(const row of t.rows){
      if(fold>=0&&row[fold]&&!ids.has(row[fold]))errors.push(`${row[0]}: fold_id inexistente ${row[fold]}`);
      if(typ>=0&&row[typ]&&!ids.has(row[typ]))errors.push(`${row[0]}: typ_id inexistente ${row[typ]}`);
      if(dataObj>=0&&row[dataObj]&&!ids.has(row[dataObj]))errors.push(`${row[0]}: pDataObj inexistente ${row[dataObj]}`);
      if(dataFolder>=0&&row[dataFolder]&&!ids.has(row[dataFolder]))errors.push(`${row[0]}: pDataFolder inexistente ${row[dataFolder]}`);
      if(name==="IntGrf"&&!row[t.columns.indexOf("loc_name(a:40)")])errors.push(`${row[0]}: nombre gráfico vacío`);
      if(name==="StaCubic"){
        if(ids.get(row[2])!=="ElmTerm")errors.push(`${row[0]}: terminal inexistente ${row[2]}`);
        if(!ids.has(row[4]))errors.push(`${row[0]}: equipo inexistente ${row[4]}`);
        if(!/^[01]$/.test(row[3]))errors.push(`${row[0]}: obj_bus inválido`);
      }
    }
  }
  if(errors.length)throw new Error(`DGS no válido:\n${errors.join("\n")}`);
}

/** DGS ASCII 5.0: red eléctrica y coordenadas, no un diagrama unifilar. */
export function serializeDgs(data:GeoJsonObject,options:Options={}):string{
  const complete=feats(data),requested=new Set((options.feederIds||(options.feederId?[options.feederId]:[])).map(v=>clean(v)).filter(Boolean)),filtered=requested.size>0;
  const selected=filtered?complete.filter(f=>{const p=f.properties||{};return requested.has(clean(p.feeder_id))||(p.network_role==="tie"&&requested.has(clean(p.from_feeder_id))&&requested.has(clean(p.to_feeder_id)))}):complete;
  if(filtered&&!selected.length)throw new Error("La selección de alimentadores no contiene elementos exportables");
  const refs=new Set(selected.flatMap(f=>[clean(f.properties?.from_bus),clean(f.properties?.to_bus),clean(f.properties?.bus),clean(f.properties?.lv_bus)]).filter(Boolean));
  const all=filtered?complete.filter(f=>selected.includes(f)||(["bus","external_grid"].includes(clean(f.properties?.element_type,"bus"))&&refs.has(rawId(f,"")))):complete;
  const tables=new Map<string,Table>(),add=(name:string,columns:string[],row:string[])=>{if(!tables.has(name))tables.set(name,{columns,rows:[]});tables.get(name)!.rows.push(row)};
  // En General, ID es una clave de fila; PowerFactory busca literalmente
  // Descr=Version y toma la versión desde Val.
  add("General",["ID(a:40)","Descr(a:40)","Val(a:40)"],["1","Version","5.0"]);
  add("General",["ID(a:40)","Descr(a:40)","Val(a:40)"],["2","Source","FLJ"]);
  const grid="NET_000001"; add("ElmNet",["ID(a:40)","loc_name(a:40)","fold_id(p)","frnom(r)"],[grid,"Red electrica exportada","","60"]);
  const diagram="DIA_000001";
  add("IntGrfnet",["ID(a:40)","loc_name(a:40)","fold_id(p)","grid_on(i)","ortho_on(i)","snap_on(i)","pDataFolder(p)"],[diagram,"Mapa geografico de alimentadores","","0","0","0",grid]);
  const coordinates=all.flatMap(f=>f.geometry?.type==="Point"?[f.geometry.coordinates]:f.geometry?.type==="LineString"?f.geometry.coordinates:[]).filter(c=>Number.isFinite(Number(c[0]))&&Number.isFinite(Number(c[1])));
  const lons=coordinates.map(c=>Number(c[0])),lats=coordinates.map(c=>Number(c[1])),minLon=Math.min(...lons),maxLon=Math.max(...lons),minLat=Math.min(...lats),maxLat=Math.max(...lats),cosLat=Math.max(.2,Math.cos(((minLat+maxLat)/2)*Math.PI/180)),span=Math.max((maxLon-minLon)*cosLat,maxLat-minLat,1e-6);
  // Un lienzo fijo de 240 mm aplasta redes GIS grandes. La extensión crece
  // con la cantidad de coordenadas, conservando la relación geográfica.
  const drawingSpan=Math.max(240,Math.min(5000,Math.sqrt(coordinates.length)*12)),scale=drawingSpan/span;
  const project=(c:Position):[number,number]=>[(Number(c[0])-minLon)*cosLat*scale+10,(maxLat-Number(c[1]))*scale+10];
  let graphicIndex=0,connectionIndex=0;
  // En diagramas GIS densos PowerFactory escala también las etiquetas con el
  // objeto gráfico. Una escala uniforme evita nodos grandes y textos gigantes.
  const graphicAt=(obj:string,p:[number,number],symbol:string,_sizeX=1,_sizeY=1)=>{const id=sid("GRF",graphicIndex++);add("IntGrf",["ID(a:40)","loc_name(a:40)","fold_id(p)","iCol(i)","iRot(i)","pDataObj(p)","rCenterX(r)","rCenterY(r)","rSizeX(r)","rSizeY(r)","sSymNam(a:40)"],[id,id,diagram,"1","0",obj,num(p[0]),num(p[1]),"0.08","0.08",symbol]);return {id,p}};
  const graphic=(obj:string,_name:string,c:Position,symbol:string,sizeX=1,sizeY=1)=>graphicAt(obj,project(c),symbol,sizeX,sizeY);
  const graphicConnection=(parent:string,_name:string,a:[number,number],b:[number,number],via?:[number,number])=>{const m=via||[(a[0]+b[0])/2,(a[1]+b[1])/2] as [number,number],id=sid("GCO",connectionIndex++);add("IntGrfcon",["ID(a:40)","loc_name(a:40)","fold_id(p)","rX:SIZEROW(i)","rX:0(r)","rX:1(r)","rX:2(r)","rY:SIZEROW(i)","rY:0(r)","rY:1(r)","rY:2(r)"],[id,id,parent,"3",num(a[0]),num(m[0]),num(b[0]),"3",num(a[1]),num(m[1]),num(b[1])])};
  const busMap=new Map<string,string>(),busPosition=new Map<string,[number,number]>(),kv=new Map<string,number>();
  const terminals=all.filter(f=>f.geometry?.type==="Point"&&["bus","external_grid"].includes(clean(f.properties?.element_type,"bus")));
  terminals.forEach((f,i)=>{const p=(f.properties||{}) as Props,o=rawId(f,`BUS_${i+1}`),id=sid("BUS",i),c=xy(f);if(busMap.has(o))throw new Error(`ID de barra duplicado: ${o}`);busMap.set(o,id);busPosition.set(o,project(c));kv.set(id,Number(p.nominal_kv||p.vn_kv||22.9));add("ElmTerm",["ID(a:40)","loc_name(a:40)","fold_id(p)","chr_name(a:20)","iUsage(i)","uknom(r)","outserv(i)","GPSlat(r)","GPSlon(r)"],[id,shortLabel(id),grid,foreignName(p.name||o),"2",num(p.nominal_kv??p.vn_kv,22.9),off(p),num(c[1]),num(c[0])]);graphic(id,shortLabel(id),c,"PointTerm",.65,.65)});
  if(!busMap.size)throw new Error("La selección no contiene barras eléctricas");
  let oi=0,ti=0,ci=0,ai=terminals.length;
  const connect=(obj:string,busRaw:string,side:0|1)=>{const bus=busMap.get(busRaw);if(!bus)throw new Error(`El elemento ${obj} referencia la barra inexistente ${busRaw}`);add("StaCubic",["ID(a:40)","loc_name(a:40)","fold_id(p)","obj_bus(i)","obj_id(p)"],[sid("CUB",ci++),`${obj}_${side+1}`,bus,String(side),obj])};
  const aux=(name:string,p:Props,c:Position)=>{const raw=`__AUX_${ai}`,id=sid("BUS",ai++),position=project(c);busMap.set(raw,id);busPosition.set(raw,position);kv.set(id,Number(p.vn_lv_kv||.4));add("ElmTerm",["ID(a:40)","loc_name(a:40)","fold_id(p)","chr_name(a:20)","iUsage(i)","uknom(r)","outserv(i)","GPSlat(r)","GPSlon(r)"],[id,shortLabel(id),grid,foreignName(name),"2",num(p.vn_lv_kv,.4),off(p),num(c[1]),num(c[0])]);graphicAt(id,position,"PointTerm",.65,.65);return raw};
  const addTypeAndTransformer=(id:string,typeId:string,name:string,p:Props,from:string,to:string)=>{
    const rated=Number(p.sn_mva||0)||Number(p.sn_kva||0)/1000||.1;
    add("TypTr2",["ID(a:40)","loc_name(a:40)","fold_id(p)","strn(r)","utrn_h(r)","utrn_l(r)","uktr(r)","pcutr(r)"],[typeId,`${name} tipo`,grid,num(rated,.1),num(p.vn_hv_kv,kv.get(busMap.get(from)!)||22.9),num(p.vn_lv_kv,kv.get(busMap.get(to)!)||.4),num(p.vk_percent??p.uk_percent,6),num(p.copper_loss_kw,0)]);
    add("ElmTr2",["ID(a:40)","loc_name(a:40)","fold_id(p)","typ_id(p)","chr_name(a:20)","outserv(i)"],[id,shortLabel(id),grid,typeId,foreignName(name),off(p)]);
  };
  all.filter(f=>f.geometry?.type==="LineString").forEach(f=>{
    const p=(f.properties||{}) as Props,o=rawId(f,`RAMA_${oi+1}`),from=clean(p.from_bus),to=clean(p.to_bus),kind=clean(p.element_type,"line").toLowerCase(),tr=kind.includes("transform"),id=sid(tr?"TR2":"LNE",oi++),typeId=sid(tr?"TTR":"TLN",ti++),label=shortLabel(id);
    if(!from||!to)throw new Error(`El tramo ${o} no tiene from_bus y to_bus`);
    if(tr)addTypeAndTransformer(id,typeId,o,p,from,to);
    else{
      add("TypLne",["ID(a:40)","loc_name(a:40)","fold_id(p)","rline(r)","xline(r)","InomAir(r)","systp(i)"],[typeId,`${label} tipo`,grid,num(p.r_ohm_per_km,.2),num(p.x_ohm_per_km,.4),num(p.max_current_ka,.4),kind.includes("cable")?"0":"1"]);
      add("ElmLne",["ID(a:40)","loc_name(a:40)","fold_id(p)","typ_id(p)","chr_name(a:20)","dline(r)","outserv(i)"],[id,label,grid,typeId,foreignName(p.name||o),num(p.length_km,1),off(p)]);
    }
    connect(id,from,0);connect(id,to,1);
    const route=f.geometry!.type==="LineString"?f.geometry.coordinates:[],center=route[Math.floor(route.length/2)]||route[0],quarter=project(route[Math.floor((route.length-1)/4)]||route[0]),threeQuarter=project(route[Math.floor(3*(route.length-1)/4)]||route.at(-1)!),g=graphic(id,label,center,tr?"d_tr2":"d_lin",tr?.45:.12,tr?.45:.12),a=busPosition.get(from),b=busPosition.get(to);
    if(a)graphicConnection(g.id,`${label} lado 1`,g.p,a,quarter);
    if(b)graphicConnection(g.id,`${label} lado 2`,g.p,b,threeQuarter);
  });
  all.filter(f=>f.geometry?.type==="Point"&&!["bus","external_grid"].includes(clean(f.properties?.element_type,"bus"))).forEach(f=>{const p=(f.properties||{}) as Props,kind=clean(p.element_type).toLowerCase(),o=rawId(f,`EQUIPO_${oi+1}`),name=clean(p.name,o),bus=clean(p.bus),c=xy(f),tr=kind.includes("transform"),sw=["switch","disconnector","fuse","recloser","breaker"].some(x=>kind.includes(x));if(!bus)throw new Error(`El componente ${o} no tiene barra de conexión`);const id=sid(tr?"TR2":sw?"COU":kind.includes("load")?"LOD":kind.includes("capacitor")||kind.includes("reactor")||kind.includes("svc")?"SHN":"GEN",oi++);let secondBus="";
    if(tr){const lv=clean(p.lv_bus)||aux(name,p,c),typeId=sid("TTR",ti++);secondBus=lv;addTypeAndTransformer(id,typeId,name,p,bus,lv);connect(id,bus,0);connect(id,lv,1)}
    else if(sw){const other=clean(p.to_bus)||aux(name,p,c);secondBus=other;add("ElmCoup",["ID(a:40)","loc_name(a:40)","fold_id(p)","chr_name(a:20)","on_off(i)","outserv(i)"],[id,shortLabel(id),grid,foreignName(name),off(p)==="0"?"1":"0",off(p)]);connect(id,bus,0);connect(id,other,1)}
    else if(kind.includes("load")){add("ElmLod",["ID(a:40)","loc_name(a:40)","fold_id(p)","chr_name(a:20)","plini(r)","qlini(r)","scale0(r)","outserv(i)"],[id,shortLabel(id),grid,foreignName(name),num(p.p_mw??p.plini??Number(p.connected_kva||0)*Number(p.power_factor||.9)/1000),num(p.q_mvar??p.qlini),"1",off(p)]);connect(id,bus,0)}
    else if(kind.includes("capacitor")||kind.includes("reactor")||kind.includes("svc")){add("ElmShnt",["ID(a:40)","loc_name(a:40)","fold_id(p)","chr_name(a:20)","qcapn(r)","outserv(i)"],[id,shortLabel(id),grid,foreignName(name),num(p.q_mvar??p.qcapn),off(p)]);connect(id,bus,0)}
    else{add("ElmGenstat",["ID(a:40)","loc_name(a:40)","fold_id(p)","chr_name(a:20)","pgini(r)","qgini(r)","outserv(i)"],[id,shortLabel(id),grid,foreignName(name),num(p.p_mw??p.pgini),num(p.q_mvar??p.qgini),off(p)]);connect(id,bus,0)}
    const symbol=tr?"d_tr2":kind.includes("load")?"d_load":kind.includes("capacitor")||kind.includes("reactor")||kind.includes("svc")?"d_shunt":sw?"d_lin":"d_sym",first=busPosition.get(bus),angle=((oi%12)*Math.PI/6),distance=tr||sw?2.5:4,base=first||project(c),devicePosition:[number,number]=[base[0]+Math.cos(angle)*distance,base[1]+Math.sin(angle)*distance],deviceSize=(tr||sw) ? .55 : .75,g=graphicAt(id,devicePosition,symbol,deviceSize,deviceSize);if(first)graphicConnection(g.id,`${o} lado 1`,g.p,first);const second=busPosition.get(secondBus);if(second)graphicConnection(g.id,`${o} lado 2`,g.p,second);
  });
  const explicit=terminals.filter(f=>clean(f.properties?.element_type)==="external_grid").map((f,i)=>rawId(f,`SOURCE_${i+1}`)),declared=((data as Network).feeders||[]).filter(f=>!filtered||requested.has(clean(f.id))).map(f=>clean(f.source_node)),sources=[...new Set([...explicit,...declared].filter(x=>busMap.has(x)))];if(!sources.length)sources.push(busMap.keys().next().value as string);
  sources.forEach(bus=>{const id=sid("XNT",oi++),name=`Red externa ${bus}`,label=shortLabel(id);add("ElmXnet",["ID(a:40)","loc_name(a:40)","fold_id(p)","chr_name(a:20)","usetp(r)","outserv(i)"],[id,label,grid,foreignName(name),"1","0"]);connect(id,bus,0);const p=busPosition.get(bus);if(p){const raw:[number,number]=[minLon+(p[0]-10)/(cosLat*scale),maxLat-(p[1]-10)/scale],g=graphic(id,label,raw,"d_sym");graphicConnection(g.id,label,g.p,p)}});
  if(!tables.has("ElmLne")&&!tables.has("ElmTr2"))throw new Error("La selección no contiene tramos eléctricos conectados");
  validateDgsModel(tables);
  const order=["General","ElmNet","ElmTerm","TypLne","ElmLne","TypTr2","ElmTr2","ElmLod","ElmXnet","ElmGenstat","ElmShnt","ElmCoup","StaCubic","IntGrfnet","IntGrf","IntGrfcon"];
  return ["* DIgSILENT PowerFactory Data Exchange Format","* DGS ASCII 5.0 - electrical model generated by FLUJOS",...order.filter(n=>tables.has(n)).map(n=>render(n,tables.get(n)!))].join("\r\n");
}
export function downloadDgs(data:GeoJsonObject,filename="modelo-electrico.dgs",options:Options={}){const url=URL.createObjectURL(new Blob([serializeDgs(data,options)],{type:"text/plain;charset=utf-8"})),a=document.createElement("a");a.href=url;a.download=filename;a.click();URL.revokeObjectURL(url)}
