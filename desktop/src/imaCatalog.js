// Standalone IMA–CNMNC nomenclature resource. Not a reference composition pack, not bundled with code.
export const IMA={title:"The New IMA List of Minerals – A Work in Progress – Updated: November 2026",
  source:"https://cnmnc.units.it/files/editor/IMA_Master_List_(2026-11).pdf",license:"CC BY-SA 3.0",
  licenseUrl:"https://creativecommons.org/licenses/by-sa/3.0/",bytes:3693875,rows:6252,
  sha256:"b2c7454ec1cc782211c0abe47831b90376d5012b7e3a99eb73ee912b1198e0fe",
  status:{A:4319,G:1128,Rd:413,Rn:290,Q:96,"A ?":6}};
export const nameKey=value=>typeof value==="string"?value.normalize("NFKC").toLowerCase():"";
export async function readImaFile(file,subtle=globalThis.crypto?.subtle){
  if(file?.size!==IMA.bytes||!subtle)throw new Error("Выберите проверенный файл ima_nomenclature.ndjson (ноябрь 2026). Другие редакции не подтверждены.");
  const bytes=await file.arrayBuffer();
  if(bytes.byteLength!==IMA.bytes)throw new Error("Размер файла изменился.");
  const sha=Array.from(new Uint8Array(await subtle.digest("SHA-256",bytes)),x=>x.toString(16).padStart(2,"0")).join("");
  if(sha!==IMA.sha256)throw new Error("SHA-256 каталога не совпадает. Файл не подключён.");
  const text=new TextDecoder("utf-8",{fatal:true}).decode(bytes);
  if(!text.endsWith("\n"))throw new Error("Неполный каталог.");
  const lines=text.slice(0,-1).split("\n"),keys=new Set(),names=new Set(),counts={};
  if(lines.length!==IMA.rows)throw new Error("Не совпадает количество записей IMA.");
  const goodText=v=>typeof v==="string"&&v.length>0&&v.length<=300;
  const rows=lines.map(line=>{
    const r=JSON.parse(line);
    if(!goodText(r.name)||!goodText(r.display_name)||!goodText(r.search_key)||!Object.hasOwn(IMA.status,r.ima_status_raw)||
       typeof r.ima_number_or_year_raw!=="string"||r.observation_kind!=="nomenclature-only"||r.comparable_as_measured!==false||
       r.formula_text_transcribed!==false||r.formula_kind!=="nominal-reference-only-not-measured"||r.group!==null||
       !Number.isInteger(r.source_pdf_page)||r.source_pdf_page<3||r.source_pdf_page>244||!Number.isInteger(r.source_table_row)||r.source_table_row<1||(r.source_pdf_page===3&&r.source_table_row<2)||
       keys.has(r.search_key)||names.has(r.name))throw new Error("Не совпадает схема отдельно проверенной номенклатуры.");
    keys.add(r.search_key);names.add(r.name);counts[r.ima_status_raw]=(counts[r.ima_status_raw]||0)+1;
    return {name:r.name,display_name:r.display_name,search_key:r.search_key,status:r.ima_status_raw,number:r.ima_number_or_year_raw,page:r.source_pdf_page,row:r.source_table_row};
  });
  if(Object.entries(IMA.status).some(([k,n])=>counts[k]!==n))throw new Error("Не совпадают исходные статусы IMA.");
  return rows;
}
const selectorKey=v=>JSON.stringify([v.dataset_id,v.version]);
export const measuredFilter={domain:"mineral",observation_kind:"measured"};
export function verifiedCoverage(result,selectors,filters,expectedDatasets){
  if(!result?.totals||!Array.isArray(result.datasets)||result.ambiguous_dataset_ids?.length||
     Object.keys(result.filters||{}).length!==Object.keys(filters).length||Object.entries(filters).some(([k,v])=>result.filters[k]!==v)||
     result.datasets.length!==selectors.length||new Set(result.datasets.map(selectorKey)).size!==selectors.length||
     selectors.some(x=>!result.datasets.some(y=>selectorKey(x)===selectorKey(y))))return null;
  if(expectedDatasets&&result.datasets.some(item=>{const expected=expectedDatasets.find(x=>selectorKey(x)===selectorKey(item));
    return !expected||expected.data_sha256!==item.data_sha256||expected.content_sha256!==item.content_sha256;}))return null;
  return result;
}
// All badge evidence is from exact published labels in measured-only coverage. No counts pooled from per-release facets.
export function measuredNameIndex(result,selectors,unavailable=false,expectedDatasets){
  if(!verifiedCoverage(result,selectors,measuredFilter,expectedDatasets))return null;
  const originals=new Map(),canonical=new Map();let incomplete=Boolean(unavailable||result.unavailable?.length);
  for(const item of result.datasets){
    const coverage=item.coverage||{},dims=coverage.dimensions||{};
    if(!Array.isArray(dims.phase_original)||!Array.isArray(dims.phase)||!Array.isArray(coverage.dimension_truncated_fields))incomplete=true;
    if(coverage.dimension_truncated_fields?.some(k=>k==="phase_original"||k==="phase"))incomplete=true;
    for(const [field,target] of [["phase_original",originals],["phase",canonical]])for(const entry of dims[field]||[]){
      if(typeof entry.value!=="string"||!entry.value||!(entry.count>0))continue;
      const key=nameKey(entry.value);if(!target.has(key))target.set(key,new Set());target.get(key).add(entry.value);
    }
  }
  return {originals,canonical,incomplete};
}
export function nameAvailability(row,index){
  if(!index)return {state:"unchecked",original:[],canonical:[]};
  const key=nameKey(row.name),original=[...(index.originals.get(key)||[])].sort(),canonical=[...(index.canonical.get(key)||[])].sort();
  const state=original.length?"exact_label":canonical.length?"canonical_only":index.incomplete?"incomplete":"no_exact_label";
  return {state,original,canonical};
}
