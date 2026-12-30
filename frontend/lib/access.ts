import type { Role, Type } from '@/types';

// What a role may do, in words. The server asks the same two columns of the role.
export const RIGHTS: { key: 'may_manage_reports' | 'may_manage_people'; does: string }[] = [
  { key: 'may_manage_reports', does: 'upload and remove reports, and set private pages' },
  { key: 'may_manage_people', does: 'manage people and types' },
];

type Access = Pick<Type, 'role' | 'groups'>;

// What somebody gains and loses, as sentences to read before saving.
export function explainChange(before: Access, after: Access, roles: Role[]): string[] {
  const may = (access: Access, key: (typeof RIGHTS)[number]['key']) =>
    roles.find((role) => role.name === access.role)?.[key] ?? false;
  const gained = RIGHTS.filter(({ key }) => may(after, key) && !may(before, key));
  const lost = RIGHTS.filter(({ key }) => may(before, key) && !may(after, key));
  const opened = after.groups.filter((group) => !before.groups.includes(group));
  const closed = before.groups.filter((group) => !after.groups.includes(group));

  return [
    ...gained.map(({ does }) => `Can now also ${does}.`),
    ...lost.map(({ does }) => `Can no longer ${does}.`),
    ...(opened.length ? [`Can now also read reports for ${opened.join(', ')}.`] : []),
    ...(closed.length ? [`Can no longer read reports for ${closed.join(', ')}.`] : []),
  ];
}
