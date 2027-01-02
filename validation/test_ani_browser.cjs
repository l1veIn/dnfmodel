"use strict";
// Run: node validation/test_ani_browser.cjs
const assert = require("node:assert/strict");
const B = require("../scripts/workbench/static/ani_browser.js");
let count = 0;
const check = (name, run) => { run(); count++; console.log(`PASS ${name}`); };
const active = (id, extra = {}) => ({id, role: "gunner_at", name: id, kind: "active", growtypes: [2], commonSkill: false, animationIds: [id + ".ani"], ...extra});
const filter = {role: "gunner_at", kind: "active", growtype: "2", query: ""};

check("native job indices and duplicate source names are preserved", () => {
  const jobs = B.jobsForRole({growtypeNames: {0: "神枪手", 1: "漫游枪手", 2: "枪炮", 5: "神枪手"},
    jobs: [{growtype: 2, name: "枪炮师"}]});
  assert.deepEqual(jobs.map(job => [job.id, job.name]), [["0", "神枪手"], ["1", "漫游枪手"], ["2", "枪炮师"], ["5", "神枪手"]]);
});

check("common skills are shared while actual job-only skills remain filtered", () => {
  const common = active("common", {growtypes: [0], commonSkill: true});
  assert.equal(B.membership(common, "1"), "match"); assert.equal(B.membership(common, "4"), "match");
  assert.equal(B.membership(active("gunner"), "2"), "match");
  assert.equal(B.membership(active("gunner"), "1"), "none");
  assert.equal(B.membership(active("learnable", {growtypes: [4], learnableGrowtypes: [2, 4]}), "2"), "match");
});

check("unknown job ownership remains reachable and is never guessed", () => {
  const unknown = active("unknown", {growtypes: []});
  assert.equal(B.membership(unknown, "2"), "unknown");
  assert.equal(B.membership(unknown, "unknown"), "match");
  assert.deepEqual(B.groupSkills([unknown], filter).unknownMembership.map(skill => skill.id), ["unknown"]);
});

check("passive attributes are not counted as missing active performances", () => {
  const passive = active("passive", {kind: "passive", animationIds: []});
  const result = B.groupSkills([passive], {...filter, kind: "passive"});
  assert.deepEqual(result.ready.map(skill => skill.id), ["passive"]);
  assert.equal(result.pending.length, 0);
  assert.equal(B.groupSkills([passive], filter).ready.length, 0);
});

check("known, pending, candidate and unknown-type skills retain distinct status", () => {
  const skills = [active("ready"), active("pending", {animationIds: []}), active("candidate", {status: "candidate"}), active("unknown-kind", {kind: "unknown"})];
  const groups = B.groupSkills(skills, filter);
  assert.deepEqual(groups.ready.map(skill => skill.id), ["ready"]);
  assert.deepEqual(groups.pending.map(skill => skill.id), ["pending"]);
  assert.deepEqual(groups.candidate.map(skill => skill.id), ["candidate"]);
  assert.deepEqual(groups.unknownKind.map(skill => skill.id), ["unknown-kind"]);
  assert.equal(Object.values(groups).flat().length, skills.length);
});

check("search finds display/original names, English names and skill codes", () => {
  const skill = active("m3", {displayName: "M3 喷火器", originalName: "M3 噴火器", name2: "Flamethrower", skillId: 14});
  for (const query of ["喷火", "噴火", "flamethrower", "14"]) assert.equal(B.matchesQuery(skill, query), true);
  assert.equal(B.matchesQuery(skill, "plasmaboost"), false);
});

check("pending skills are visible by default; unknown/candidate can stay collapsed", () => {
  assert.equal(B.groupOpen("pending"), true);
  assert.equal(B.groupOpen("unknownMembership"), false);
  assert.equal(B.groupOpen("candidate"), false);
  assert.equal(B.groupOpen("pending", {collapsed: new Set(["pending"])}), false);
  assert.equal(B.groupOpen("unknownMembership", {query: "M3"}), true);
  assert.equal(B.groupOpen("pending", {query: "M3", collapsed: new Set(["pending"])}), true);
});

check("empty official icon, missing icon and visible icon stay distinguishable", () => {
  assert.equal(B.iconState({icon: {available: true, empty: true}, iconUrl: "/real.png"}).kind, "empty");
  assert.equal(B.iconState({icon: {available: false}, iconUrl: "/missing.png"}).kind, "missing");
  const visible = {icon: {available: true, empty: false}, iconUrl: "/real.png"};
  assert.deepEqual(B.iconState(visible), {kind: "image", url: "/real.png"});
  assert.equal(B.iconState(visible, true).kind, "missing");
  assert.equal(B.iconState({iconUrl: "/unconfirmed.png"}).kind, "unknown");
});

check("explicit compositions are previewable without inventing unresolved content", () => {
  assert.equal(B.previewable({composition: {primaryAnimationId: "actual-ani"}}), true);
  assert.equal(B.previewable({composition: null, animationIds: []}), false);
});

console.log(`${count} ANI browser checks passed.`);
