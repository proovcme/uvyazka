import test from 'node:test';
import assert from 'node:assert/strict';
import {makeFrame} from '../public/site-overview.js';

const sheet={doc_id:'sheet',sha256:'demo',page:2,crop:'10,5,720,360',paper:'850,500'};
const base={doc_id:'sheet',sheet_hash:'demo',sha256:'demo',page:2,crop:sheet.crop,
  east:100,north:200,denominator:500,rotation:0};

test('site coordinates share the same origin, drawing scale and elevation',()=>{
  const frame=makeFrame(base,sheet);
  assert.ok(Math.abs(frame.width-127)<1e-8);
  assert.ok(Math.abs(frame.height-63.5)<1e-8);
  assert.deepEqual(frame.toPlan([107,213,4.2],1),[7,13,4.2]);
  assert.deepEqual(frame.toPlan([107000,213000,4200],.001),[7,13,4.2]);
  const rotated=makeFrame({...base,rotation:90},sheet).toPlan([107,213,4],1);
  assert.ok(Math.abs(rotated[0]+13)<1e-8&&Math.abs(rotated[1]-7)<1e-8);
  assert.equal(rotated[2],4);
});

test('a different sheet, page, crop or invalid reference cannot position a model',()=>{
  for(const record of [{doc_id:'other'},{sha256:'other'},{page:1},{source_changed:true},
     {crop:'10,5,650,360'},{east:null},{denominator:0}]){
    assert.throws(()=>makeFrame({...base,...record},sheet));
  }
  const frame=makeFrame(base,sheet);
  assert.throws(()=>frame.toPlan([2,NaN,5],1));
  assert.throws(()=>frame.toPlan([2,1,5],-1));
});
