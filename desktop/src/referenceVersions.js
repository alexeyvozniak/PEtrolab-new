import {datasetKey} from "./referencePreferences";
const SHA=/^[a-f0-9]{64}$/;
export const versionSelector=item=>({dataset_id:item.dataset_id,version:item.version});

export function versionGroups(catalog=[]) {
  const groups=new Map();
  for(const item of catalog||[]){
    if(!groups.has(item.dataset_id))groups.set(item.dataset_id,[]);
    groups.get(item.dataset_id).push(item);
  }
  return groups;
}

/** Never infer chronology or scientific approval from version strings. */
export function revisionParent(data,catalog=[]) {
  const parent=data?.source_metadata?.revision_parent;
  if(parent==null)return null;
  if(typeof parent!=="object"||Array.isArray(parent)||parent.dataset_id!==data.dataset_id||
    typeof parent.version!=="string"||!parent.version||parent.version===data.version||!SHA.test(parent.data_sha256||"")){
    return {status:"invalid",parent:null};
  }
  const exact=(catalog||[]).find(item=>item.dataset_id===parent.dataset_id&&item.version===parent.version);
  return {status:!exact?"not_installed":exact.data_sha256===parent.data_sha256?"matched":"checksum_mismatch",parent:{...parent}};
}

export function linkedRevisions(data,catalog=[]) {
  return (catalog||[]).filter(item=>{
    const linkage=revisionParent(item,catalog);
    return linkage?.status==="matched"&&linkage.parent.dataset_id===data.dataset_id&&linkage.parent.version===data.version&&item.dataset_id===data.dataset_id;
  });
}

/** Only an explicit choice resolves a multi-version ID. Missing choices
    never silently select another installed version. */
export function resolveVersionScope(catalog,choices={}) {
  const groups=versionGroups(catalog), selectors=[],unresolved=[],review=[];
  for(const [id,versions] of groups){
    const pinned=Object.hasOwn(choices,id)?choices[id]:undefined;
    if(versions.length>1||pinned!==undefined){
      const chosen=versions.find(item=>datasetKey(item)===pinned);
      review.push({id,versions,chosen:chosen||null,missing:Boolean(pinned&&!chosen)});
      if(!chosen){unresolved.push(id);continue;}
      selectors.push(versionSelector(chosen));
    }else selectors.push(versionSelector(versions[0]));
  }
  for(const id of Object.keys(choices))if(!groups.has(id)){
    review.push({id,versions:[],chosen:null,missing:true});unresolved.push(id);
  }
  return {selectors:unresolved.length?null:selectors,unresolved,review};
}

export function versionChoiceOptions(inventory,selectedDataset,resolvedInventory) {
  if(selectedDataset?.coverage?.dimensions)return selectedDataset.coverage.dimensions;
  const source=resolvedInventory?.totals?.dimensions||inventory?.totals?.dimensions;
  if(source)return source;
  // The backend deliberately withheld a total. Preserve filter vocabulary,
  // but do not add overlapping versions' counts or invent exact coverage.
  const values={};
  for(const item of inventory?.datasets||[])for(const [field,rows] of Object.entries(item.coverage?.dimensions||{})){
    const map=values[field]||new Map();
    for(const row of rows)map.set(row.value,{value:row.value,count:null});
    values[field]=map;
  }
  return Object.fromEntries(Object.entries(values).map(([field,map])=>[field,[...map.values()]]));
}

export function conflictingSelectedVersion(candidate,selected,catalog) {
  if(!SHA.test(candidate?.data_sha256||""))return undefined;
  const items=selected.map(item=>(catalog||[]).find(data=>datasetKey(data)===datasetKey(item))).filter(Boolean);
  return items.find(item=>item.dataset_id!==candidate.dataset_id&&item.data_sha256===candidate.data_sha256);
}

/** Preserve a chosen version of an ambiguous ID, never automatically
    exchange it for a lexically newer release. */
export function compatibleWithPinned(compatible,selected,catalog,counts,rawAxes) {
  const groups=versionGroups(catalog);
  // Even if only one revision is chemically compatible, it still requires
  // an explicit user version choice. Never automatically replace an old pin
  // with its revised sibling based on chemistry alone.
  const combined=compatible.filter(item=>(groups.get(item.dataset_id)||[]).length<=1).map(versionSelector);
  for(const item of selected){
    if((groups.get(item.dataset_id)||[]).length<2)continue;
    const current=(catalog||[]).find(data=>datasetKey(data)===datasetKey(item));
    if(!current)continue;
    const stats=counts.get(datasetKey(item));
    if(!stats||!(rawAxes?stats.plottable_total>0:stats.total>0))continue;
    // Remove any auto-selected alternative of this ID, because the user
    // previously pinned this exact release. Avoid duplicate-content pairs.
    const without=combined.filter(candidate=>candidate.dataset_id!==item.dataset_id);
    if(conflictingSelectedVersion(current,without,catalog))continue;
    combined.splice(0,combined.length,...without,versionSelector(item));
  }
  return combined;
}
