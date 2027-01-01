import {test} from 'node:test';
import assert from 'node:assert/strict';
import {webcrypto} from 'node:crypto';
import {IMA,readImaFile,measuredFilter,measuredNameIndex,nameAvailability,verifiedCoverage,nameKey} from '../src/imaCatalog.js';
const selectors=[{dataset_id:'source',version:'old'}];
const datasets=[{...selectors[0],data_sha256:'a',content_sha256:'b',coverage:{dimensions:{phase_original:[{value:'Pyrite',count:3},{value:'Ferrohögbomite-2N2S',count:1}],phase:[{value:'pyrite',count:3},{value:'calcite',count:5}]},dimension_truncated_fields:[]}}];
const result={totals:{records:9},datasets,filters:measuredFilter,ambiguous_dataset_ids:[],unavailable:[]};
test('only exact normalized published names; generic canonical label not species availability',()=>{
 const index=measuredNameIndex(result,selectors,false,datasets);
 assert.equal(nameAvailability({name:'PYRITE'},index).state,'exact_label');
 assert.deepEqual(nameAvailability({name:'Pyrite'},index).original,['Pyrite']);
 assert.equal(nameAvailability({name:'Calcite'},index).state,'canonical_only');
 assert.equal(nameAvailability({name:'Ferrogogbomite-2N2S'},index).state,'no_exact_label');
 assert.equal(nameAvailability({name:'Ferrohogbomite-2N2S'},index).state,'no_exact_label');
 assert.equal(nameAvailability({name:'Ferroho\u0308gbomite-2N2S'},index).state,'exact_label');
 assert.equal(nameAvailability({name:'Pyrit'},index).state,'no_exact_label');
 assert.equal(nameAvailability({name:'Pyrite grains'},index).state,'no_exact_label');
 assert.equal(nameKey('NH₄'),'nh4');
});
test('no negative claim on truncated/unavailable/ambiguous or wrong scope',()=>{
 const partial={...result,datasets:[{...datasets[0],coverage:{...datasets[0].coverage,dimension_truncated_fields:['phase_original']}}]};
 assert.equal(nameAvailability({name:'Rare mineral'},measuredNameIndex(partial,selectors)).state,'incomplete');
 assert.equal(nameAvailability({name:'Pyrite'},measuredNameIndex(partial,selectors)).state,'exact_label');
 assert.equal(nameAvailability({name:'Rare mineral'},measuredNameIndex(result,selectors,true)).state,'incomplete');
 assert.equal(measuredNameIndex({...result,totals:null,ambiguous_dataset_ids:[{dataset_id:'source'}]},selectors),null);
 assert.equal(verifiedCoverage(result,[{...selectors[0],version:'new'}],measuredFilter),null);
 assert.equal(verifiedCoverage(result,selectors,{domain:'mineral',observation_kind:'aggregate'}),null);
 assert.equal(verifiedCoverage(result,selectors,measuredFilter,[{...datasets[0],content_sha256:'stale'}]),null);
});
test('inexact file sizes and tampered bytes rejected before parsing, no arbitrary names loaded',async()=>{
 await assert.rejects(readImaFile({size:1},webcrypto.subtle),/выберите/i);
 await assert.rejects(readImaFile({size:IMA.bytes,arrayBuffer:async()=>new ArrayBuffer(IMA.bytes)},webcrypto.subtle),/SHA-256/);
});
