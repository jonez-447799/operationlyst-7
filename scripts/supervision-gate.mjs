#!/usr/bin/env node
/**
 * Operationalyst-7 Supervision & Mathematical Invariants Gate
 * Enforces constitutional rules from AGENTS.md in CI and pre-merge checks.
 */

import fs from 'fs';
import path from 'path';
import { spawnSync } from 'child_process';

const ROOT = process.cwd();
const failures = [];
const passes = [];

function check(label, condition, detail) {
  if (condition) {
    passes.push(`PASS: ${label}`);
  } else {
    failures.push(`FAIL: ${label}${detail ? ` — ${detail}` : ''}`);
  }
}

function walkFiles(dir, exts, out = []) {
  if (!fs.existsSync(dir)) return out;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (entry.name === 'node_modules' || entry.name === '.git' || entry.name === 'dist') continue;
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      walkFiles(full, exts, out);
    } else if (!exts || exts.some((e) => entry.name.endsWith(e))) {
      out.push(full);
    }
  }
  return out;
}

// 1. Merge conflict markers across repo source/engine/tests/workflows
const conflictTargets = [
  ...walkFiles(path.join(ROOT, 'src')),
  ...walkFiles(path.join(ROOT, 'engine')),
  ...walkFiles(path.join(ROOT, 'tests')),
  ...walkFiles(path.join(ROOT, 'schemas')),
  ...walkFiles(path.join(ROOT, '.github')),
  path.join(ROOT, 'server.ts'),
  path.join(ROOT, 'AGENTS.md'),
];
const conflictHits = [];
for (const file of conflictTargets) {
  if (!fs.existsSync(file)) continue;
  const content = fs.readFileSync(file, 'utf8');
  if (/^(<{7}|={7}|>{7})(\s|$)/m.test(content)) {
    conflictHits.push(path.relative(ROOT, file));
  }
}
check('No merge conflict markers', conflictHits.length === 0, conflictHits.join(', '));

// 2. Constitutional AGENTS.md completeness
const agentsPath = path.join(ROOT, 'AGENTS.md');
const agentsContent = fs.existsSync(agentsPath) ? fs.readFileSync(agentsPath, 'utf8') : '';
const requiredAgentsPatterns = [
  ['P1-P5 & Section 43B(h)', /43B\(h\)/i],
  ['Zero LLM Math & Python Decimal', /ZERO LLM MATH[\s\S]*Decimal/i],
  ['7-Rule Indian ERP Sanitizer', /7-Rule Indian ERP Sanitizer/i],
  ['SP-2210 + 18 critical CNC/VMC spares', /SP-2210[\s\S]*18 critical CNC\/VMC/i],
  ['G1-G8 Poka-Yoke release gates', /Poka-Yoke Release Gates/i],
  ['Data Separation Public (1,420 / 6.85 Cr)', /1,420 SKUs[\s\S]*6\.85 Cr/i],
  ['Data Separation QA (OP-2026-001 / 420 / 9.87 Cr)', /OP-2026-001[\s\S]*420 SKUs[\s\S]*9\.87 Cr/i],
  ['70-22-8 palette (zero bright green)', /70-22-8[\s\S]*Zero bright green/i],
  ['UDYAM-TN-02-0444630 & 0% GST Bill of Supply & C.JONES SNOWIN', /C\.JONES SNOWIN[\s\S]*UDYAM-TN-02-0444630[\s\S]*0% GST Bill of Supply/i],
  ['agent-prisma STANDBY', /agent-prisma[\s\S]*STANDBY/i],
];
for (const [name, rx] of requiredAgentsPatterns) {
  check(`AGENTS.md contains ${name}`, rx.test(agentsContent), 'Missing constitutional section');
}

// 3. Strict Data Separation Law in src/ (excluding src/tests/)
const srcUiFiles = walkFiles(path.join(ROOT, 'src'), ['.ts', '.tsx', '.js', '.jsx']).filter(
  (f) => !f.includes(`${path.sep}src${path.sep}tests${path.sep}`)
);
const dataLeakHits = [];
for (const file of srcUiFiles) {
  const txt = fs.readFileSync(file, 'utf8');
  if (/(OP-2026-001|9\.87\s*Cr|44\.62\s*L|27\.40\s*L)/i.test(txt)) {
    dataLeakHits.push(path.relative(ROOT, file));
  }
}
check(
  'Data Separation Law (no OP-2026-001 / 9.87 Cr QA numbers in src/ UI)',
  dataLeakHits.length === 0,
  `Leaked in: ${dataLeakHits.join(', ')}`
);

// 4. 70-22-8 Palette Enforcement (zero emerald- or bright green hexes in src/)
const emeraldHits = [];
const hexGreenHits = [];
for (const file of walkFiles(path.join(ROOT, 'src'), ['.ts', '.tsx', '.css', '.js', '.jsx'])) {
  const txt = fs.readFileSync(file, 'utf8');
  if (/emerald-/.test(txt)) {
    emeraldHits.push(path.relative(ROOT, file));
  }
  if (/#(10b981|34d399|059669|6ee7b7)/i.test(txt)) {
    hexGreenHits.push(path.relative(ROOT, file));
  }
}
check('70-22-8 Palette: zero emerald-* classes in src/', emeraldHits.length === 0, emeraldHits.join(', '));
check('70-22-8 Palette: zero bright-green hexes (#10b981/#34d399) in src/', hexGreenHits.length === 0, hexGreenHits.join(', '));

// 5. OP-14 Security: zero hardcoded operationalyst-local-dev-key fallback in src/ or server.ts
const devKeyHits = [];
for (const file of [...walkFiles(path.join(ROOT, 'src'), ['.ts', '.tsx']), path.join(ROOT, 'server.ts')]) {
  if (!fs.existsSync(file)) continue;
  const txt = fs.readFileSync(file, 'utf8');
  if (txt.includes('operationalyst-local-dev-key')) {
    devKeyHits.push(path.relative(ROOT, file));
  }
}
check(
  'OP-14 Fail-Closed Auth: zero hardcoded operationalyst-local-dev-key in src/ or server.ts',
  devKeyHits.length === 0,
  devKeyHits.join(', ')
);

// 6. Stale Operationalyst- references in metadata.json
const metaPath = path.join(ROOT, 'metadata.json');
const metaRaw = fs.existsSync(metaPath) ? fs.readFileSync(metaPath, 'utf8') : '';
check(
  'metadata.json free of trailing Operationalyst- repo ref',
  !/Operationalyst-["\s]/.test(metaRaw) && metaRaw.includes('Operationalyst-7'),
  'Update metadata.json to Operationalyst-7'
);

// 7. Required files exist (engine, tests, cloud, skills)
const requiredFiles = [
  'engine/__init__.py',
  'engine/validation_gate.py',
  'engine/cli.py',
  'tests/test_validation_gate.py',
  'tests/test_hypothesis_250_ledgers.py',
  'tests/test_desk_handoff_schema.py',
  'schemas/op_desk_handoff_v5.json',
  'cloud/Dockerfile',
  'cloud/deploy_asia_south1.sh',
  '.agents/skills/audit-reconcile/SKILL.md',
  '.agents/skills/conductor/SKILL.md',
  '.agents/skills/ralph-loop/SKILL.md',
  '.agents/skills/coderabbit-review/SKILL.md',
];
for (const rel of requiredFiles) {
  check(`Required artifact exists: ${rel}`, fs.existsSync(path.join(ROOT, rel)), 'Missing file');
}

// 8. Skills size (<256 KiB) & image-free check
const skillFiles = walkFiles(path.join(ROOT, '.agents', 'skills'));
const uiUxDataPrefix = path.join('.agents', 'skills', 'ui-ux-pro-max', 'data') + path.sep;
const oversizedSkills = [];
const binarySkillImages = [];
for (const sf of skillFiles) {
  const relSkillPath = path.relative(ROOT, sf);
  const stat = fs.statSync(sf);
  const isUiUxDataCatalog = relSkillPath.startsWith(uiUxDataPrefix) && /\.(csv|json)$/i.test(sf);
  if (stat.size > 256 * 1024 && !isUiUxDataCatalog) oversizedSkills.push(relSkillPath);
  if (/\.(png|jpe?g|gif|webp|bmp|ico|svg)$/i.test(sf)) binarySkillImages.push(relSkillPath);
}
check('Skills under 256 KiB and image-free', oversizedSkills.length === 0 && binarySkillImages.length === 0, [...oversizedSkills, ...binarySkillImages].join(', '));

// 9. Secret leak scan in tracked source files (basic high-confidence patterns)
const secretHits = [];
for (const file of [...srcUiFiles, path.join(ROOT, 'server.ts'), ...walkFiles(path.join(ROOT, 'engine'))]) {
  if (!fs.existsSync(file)) continue;
  const txt = fs.readFileSync(file, 'utf8');
  if (/(AIzaSy[0-9A-Za-z_-]{30,}|-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----|ghp_[0-9A-Za-z]{30,}|sk_live_[0-9A-Za-z]{20,})/.test(txt)) {
    secretHits.push(path.relative(ROOT, file));
  }
}
check('Zero secret leak signatures in source', secretHits.length === 0, secretHits.join(', '));

// 10. Desk Handoff Schema v5.0.0 integrity & constitutional contract gate
const handoffSchemaPath = path.join(ROOT, 'schemas', 'op_desk_handoff_v5.json');
const schemaIssues = [];
if (!fs.existsSync(handoffSchemaPath)) {
  schemaIssues.push('Missing schemas/op_desk_handoff_v5.json');
} else {
  try {
    const schema = JSON.parse(fs.readFileSync(handoffSchemaPath, 'utf8'));
    if (schema.$schema !== 'https://json-schema.org/draft/2020-12/schema') {
      schemaIssues.push('$schema must be Draft 2020-12');
    }
    if (schema.type !== 'object' || schema.additionalProperties !== false) {
      schemaIssues.push('root must be closed object (additionalProperties: false)');
    }
    const props = schema.properties ?? {};
    const defs = schema.$defs ?? {};
    if (props.schema_version?.const !== '5.0.0') schemaIssues.push('schema_version const != 5.0.0');
    if (props.brand_firewall?.const !== 'OPERATIONALYST_ONLY') schemaIssues.push('brand_firewall const != OPERATIONALYST_ONLY');
    if (props.founder?.const !== 'C.JONES SNOWIN') schemaIssues.push('founder const != C.JONES SNOWIN');
    if (props.math_mode?.const !== 'PYTHON_DECIMAL_EXACT') schemaIssues.push('math_mode const != PYTHON_DECIMAL_EXACT');
    const expectedDesks = ['OP-00', 'OP-01', 'OP-02', 'OP-03', 'OP-04', 'OP-05', 'OP-06', 'OP-07', 'OP-08', 'OP-09'];
    if (JSON.stringify(defs.desk_id?.enum) !== JSON.stringify(expectedDesks)) {
      schemaIssues.push('desk_id enum != OP-00..OP-09');
    }
    if (defs.inr_decimal?.type !== 'string' || typeof defs.inr_decimal?.pattern !== 'string') {
      schemaIssues.push('inr_decimal must be pattern-constrained string');
    }
    const expectedGates = ['G1', 'G2', 'G3', 'G4', 'G5', 'G6', 'G7', 'G8'];
    if (JSON.stringify(props.poka_yoke_gates?.required) !== JSON.stringify(expectedGates)) {
      schemaIssues.push('poka_yoke_gates required != G1..G8');
    }
    const invProps = props.invoicing?.properties ?? {};
    if (invProps.invoice_type?.const !== 'BILL_OF_SUPPLY') schemaIssues.push('invoicing.invoice_type != BILL_OF_SUPPLY');
    if (invProps.gst_rate_percent?.const !== '0') schemaIssues.push('invoicing.gst_rate_percent != "0"');
    if (invProps.gstin_present?.const !== false) schemaIssues.push('invoicing.gstin_present != false');
    if (invProps.udyam_registration?.const !== 'UDYAM-TN-02-0444630') {
      schemaIssues.push('invoicing.udyam_registration != UDYAM-TN-02-0444630');
    }
    if (invProps.founder_signoff?.const !== 'C.JONES SNOWIN') {
      schemaIssues.push('invoicing.founder_signoff != C.JONES SNOWIN');
    }
    const purgeProps = props.purge?.properties ?? {};
    if (purgeProps.purge_standard?.const !== 'NIST_SP_800_88_REV2') {
      schemaIssues.push('purge.purge_standard != NIST_SP_800_88_REV2');
    }
    if (purgeProps.purge_window_days?.const !== 14) schemaIssues.push('purge.purge_window_days != 14');
  } catch (err) {
    schemaIssues.push(`Invalid JSON: ${err instanceof Error ? err.message : String(err)}`);
  }
}
check(
  'schemas/op_desk_handoff_v5.json is valid JSON Schema Draft 2020-12 and satisfies v5.0.0 invariants',
  schemaIssues.length === 0,
  schemaIssues.join('; ')
);

// The site must actually type-check and build. Static checks alone passed while
// a duplicated src/App.tsx broke every production build (December 2026).
// Set SUPERVISION_SKIP_BUILD=1 for a fast static-only run.
if (process.env.SUPERVISION_SKIP_BUILD === '1') {
  console.log('SKIP: Type-check and production build (SUPERVISION_SKIP_BUILD=1)');
} else {
  const runNpmScript = (script) =>
    spawnSync('npm', ['run', script, '--silent'], {
      cwd: ROOT,
      encoding: 'utf8',
      shell: process.platform === 'win32',
      maxBuffer: 64 * 1024 * 1024,
    });
  const lastLines = (res) =>
    `${res.stdout ?? ''}${res.stderr ?? ''}${res.error ? String(res.error) : ''}`
      .trim()
      .split('\n')
      .slice(-12)
      .join('\n');

  const typeCheck = runNpmScript('lint');
  check('Type-check passes (npm run lint)', typeCheck.status === 0, lastLines(typeCheck));
  const build = runNpmScript('build');
  check('Production build passes (npm run build)', build.status === 0, lastLines(build));
}

for (const p of passes) console.log(p);
if (failures.length > 0) {
  console.error('\n--- SUPERVISION GATE FAILURES ---');
  for (const f of failures) console.error(f);
  process.exit(1);
}
console.log(`\nALL ${passes.length} SUPERVISION INVARIANT GATES PASSED.`);
