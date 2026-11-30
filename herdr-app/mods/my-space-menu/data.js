// Pure edits of the "space.groups" shared value. None change their input.
const norm = (d) => d ?? { groups: [], members: {} };

export function newGroup(data, id, name, spaceId) {
  name = name.trim();
  if (!name) return data;
  const d = norm(data);
  return { groups: [...d.groups, { id, name }], members: { ...d.members, [spaceId]: id } };
}

export const moveTo = (data, spaceId, groupId) => {
  const d = norm(data);
  return { ...d, members: { ...d.members, [spaceId]: groupId } };
};

export function removeFrom(data, spaceId) {
  const d = norm(data);
  const { [spaceId]: _, ...members } = d.members;
  return { ...d, members };
}

export function renameGroup(data, groupId, name) {
  name = name.trim();
  if (!name) return data;
  const d = norm(data);
  return { ...d, groups: d.groups.map((g) => (g.id === groupId ? { ...g, name } : g)) };
}

export function ungroup(data, groupId) {
  const d = norm(data);
  return {
    groups: d.groups.filter((g) => g.id !== groupId),
    members: Object.fromEntries(Object.entries(d.members).filter(([, g]) => g !== groupId)),
  };
}
