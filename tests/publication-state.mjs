import {test} from 'node:test';
import assert from 'node:assert/strict';
import {publicationWarning} from '../src/publication-state.mjs';
test('verified deployment cannot display a restoration warning', () => {
  assert.equal(publicationWarning({online:{status:'recovery_required',verified:true}}), '');
  assert.equal(publicationWarning({online:{status:'live',verified:true}}), '');
});
test('publishing hides historical failures until the operation finishes', () => {
  assert.equal(publicationWarning({online:{status:'recovery_required'},job:{action:'publish',status:'running'},last_publication_job:{status:'failed'}}), '');
});
test('interrupted deployment requires recovery while a reverted failure remains informative', () => {
  assert.match(publicationWarning({online:{status:'recovery_required',verified:false}}), /Publication suspendue/);
  assert.match(publicationWarning({online:{status:'live',verified:true},last_publication_job:{status:'failed'}}), /dernière publication a échoué/);
});

test('managed delivery waits for agency activation without claiming a failed deployment', () => {
  assert.match(publicationWarning({online:{status:'managed_pending_connection',verified:false}}), /activée par votre agence/);
});
