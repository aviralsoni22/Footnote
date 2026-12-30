import assert from 'node:assert/strict';
import test from 'node:test';

import { explainChange } from './access.ts';

const roles = [
  { name: 'Employee', may_manage_reports: false, may_manage_people: false },
  { name: 'Admin', may_manage_reports: true, may_manage_people: true },
];

test('a change of access is told before it is saved', () => {
  const analyst = { role: 'Employee', groups: ['Everyone', 'Finance'] };
  const admin = { role: 'Admin', groups: ['Everyone', 'Leadership'] };
  assert.deepEqual(explainChange(analyst, admin, roles), [
    'Can now also upload and remove reports, and set private pages.',
    'Can now also manage people and types.',
    'Can now also read reports for Leadership.',
    'Can no longer read reports for Finance.',
  ]);
  assert.deepEqual(explainChange(analyst, analyst, roles), []);
});
