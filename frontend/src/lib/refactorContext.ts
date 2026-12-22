import type { RefactorTarget } from '../types/analysis';
import type { ArchEdge, RenderSession, VerifiedEdge } from '../types/schema';

const MAX_ITEMS = 40;

function displayLabel(session: RenderSession, id: string): string {
  const renamed = session.overrides?.renamed?.[id];
  if (renamed) return renamed;
  const container = session.containers.find((c) => c.id === id);
  if (container) return container.label;
  const node = session.nodes.find((n) => n.id === id);
  return node ? node.label : id;
}

function formatEvidence(edge: VerifiedEdge): string {
  const refs = edge.evidence.slice(0, 6).map((ev) => `${ev.file}:${ev.line}`);
  const extra = edge.evidence.length > 6 ? ` (+${edge.evidence.length - 6} more)` : '';
  return `${refs.join(', ')}${extra}`;
}

function formatEdgeLine(session: RenderSession, edge: VerifiedEdge): string {
  const label = edge.label ? ` (${edge.label})` : '';
  return `- \`${edge.source}\` (${displayLabel(session, edge.source)}) -> \`${edge.target}\` (${displayLabel(session, edge.target)})${label} — evidence: \`${formatEvidence(edge)}\``;
}

function appendBlastSection(lines: string[], session: RenderSession, targetId: string | null, blastNodes?: string[]): void {
  if (!blastNodes || blastNodes.length === 0) return;
  const unique = Array.from(new Set(blastNodes)).filter((id) => id !== targetId);
  if (unique.length === 0) return;
  lines.push('', `## Blast Radius (${unique.length} impacted dependent${unique.length === 1 ? '' : 's'})`);
  for (const id of unique.slice(0, MAX_ITEMS)) {
    const label = displayLabel(session, id);
    lines.push(label !== id ? `- \`${id}\` (${label})` : `- \`${id}\``);
  }
  if (unique.length > MAX_ITEMS) {
    lines.push(`- ... and ${unique.length - MAX_ITEMS} more`);
  }
}

export function buildRefactorContext(
  session: RenderSession,
  target: RefactorTarget,
  blastNodes?: string[]
): string {
  const meta = session.session;
  const commit = meta.commit_sha ? `${meta.commit_sha}${meta.dirty ? ' (dirty)' : ''}` : 'unknown';
  const lines: string[] = [];

  if (target.kind === 'container') {
    const container = session.containers.find((c) => c.id === target.id);
    const title = displayLabel(session, target.id);
    lines.push(`# Refactor Context: ${title}`, '');
    lines.push(`- **Repository:** ${meta.name} (\`${meta.source_ref}\`)`);
    lines.push(`- **Commit:** \`${commit}\``);
    lines.push(`- **Target:** Container \`${target.id}\`${container ? ` [${container.category}]` : ''}`);
    if (container?.summary) lines.push(`- **Summary:** ${container.summary}`);

    const files = session.nodes.filter((n) => n.container_id === target.id);
    lines.push('', `## Contained Files (${files.length})`);
    for (const f of files.slice(0, MAX_ITEMS)) {
      lines.push(`- \`${f.id}\` (${f.language}, ${f.line_count}L)`);
    }
    if (files.length > MAX_ITEMS) lines.push(`- ... and ${files.length - MAX_ITEMS} more`);

    const relevant = session.edges.filter((e) => e.scope === 'hld' && (e.source === target.id || e.target === target.id));
    appendVerifiedHopSections(lines, session, target.id, relevant);
    appendBlastSection(lines, session, target.id, blastNodes);
  } else if (target.kind === 'file') {
    const node = session.nodes.find((n) => n.id === target.id);
    const owner = node ? session.containers.find((c) => c.id === node.container_id) : undefined;
    const title = displayLabel(session, target.id);
    lines.push(`# Refactor Context: ${title}`, '');
    lines.push(`- **Repository:** ${meta.name} (\`${meta.source_ref}\`)`);
    lines.push(`- **Commit:** \`${commit}\``);
    lines.push(`- **Target:** File \`${target.id}\``);
    if (node) {
      lines.push(`- **Container:** ${owner ? `${displayLabel(session, owner.id)} (\`${owner.id}\`)` : `\`${node.container_id}\``}`);
      lines.push(`- **Language / Size:** ${node.language}, ${node.line_count} lines`);
      if (node.summary) lines.push(`- **Summary:** ${node.summary}`);
      if (node.symbols.length > 0) {
        lines.push('', `## Symbols (${node.symbols.length})`);
        for (const sym of node.symbols.slice(0, 30)) {
          lines.push(`- \`${sym.kind} ${sym.name}\` (L${sym.line})${sym.summary ? ` — ${sym.summary}` : ''}`);
        }
        if (node.symbols.length > 30) lines.push(`- ... and ${node.symbols.length - 30} more`);
      }
    }

    const relevant = session.edges.filter((e) => e.scope === 'lld' && (e.source === target.id || e.target === target.id));
    appendVerifiedHopSections(lines, session, target.id, relevant);
    appendBlastSection(lines, session, target.id, blastNodes);
  } else if (target.kind === 'cycle') {
    const uniqueNodes = Array.from(new Set(target.nodes));
    const closedChain =
      target.nodes.length > 1 && target.nodes[0] !== target.nodes[target.nodes.length - 1]
        ? [...target.nodes, target.nodes[0]]
        : target.nodes;
    const nodeSet = new Set(uniqueNodes);
    const chainText = closedChain.map((id) => displayLabel(session, id)).join(' -> ');

    lines.push(`# Refactor Context: Dependency Cycle (${target.scope.toUpperCase()})`, '');
    lines.push(`- **Repository:** ${meta.name} (\`${meta.source_ref}\`)`);
    lines.push(`- **Commit:** \`${commit}\``);
    lines.push(`- **Cycle:** ${chainText}`);

    lines.push('', `## Cycle Members (${uniqueNodes.length})`);
    for (const id of uniqueNodes) {
      const c = session.containers.find((x) => x.id === id);
      const n = session.nodes.find((x) => x.id === id);
      const summary = c?.summary || n?.summary || '';
      lines.push(`- \`${id}\` (${displayLabel(session, id)})${summary ? ` — ${summary}` : ''}`);
    }

    const scoped = session.edges.filter((e) => e.scope === target.scope && nodeSet.has(e.source) && nodeSet.has(e.target));
    const verified = scoped.filter((e): e is VerifiedEdge => e.provenance === 'verified');
    const inferredCount = scoped.length - verified.length;
    lines.push('', `## Verified Cycle Edges (${verified.length})`);
    if (verified.length === 0) {
      lines.push('- None');
    } else {
      for (const edge of verified) lines.push(formatEdgeLine(session, edge));
    }
    if (inferredCount > 0) {
      lines.push('', `_Note: ${inferredCount} inferred (AI) edge${inferredCount === 1 ? '' : 's'} omitted from hard facts._`);
    }
    appendBlastSection(lines, session, null, blastNodes);
  }

  lines.push('', '> Treat only the verified edges with AST evidence above as hard constraints when refactoring.');
  return lines.join('\n');
}

function appendVerifiedHopSections(
  lines: string[],
  session: RenderSession,
  targetId: string,
  relevant: ArchEdge[]
): void {
  const verifiedIn = relevant.filter((e): e is VerifiedEdge => e.provenance === 'verified' && e.target === targetId);
  const verifiedOut = relevant.filter((e): e is VerifiedEdge => e.provenance === 'verified' && e.source === targetId);
  const inferredCount = relevant.filter((e) => e.provenance === 'inferred').length;

  lines.push('', `## Verified Inbound Dependencies (${verifiedIn.length})`);
  if (verifiedIn.length === 0) lines.push('- None');
  else for (const edge of verifiedIn) lines.push(formatEdgeLine(session, edge));

  lines.push('', `## Verified Outbound Dependencies (${verifiedOut.length})`);
  if (verifiedOut.length === 0) lines.push('- None');
  else for (const edge of verifiedOut) lines.push(formatEdgeLine(session, edge));

  if (inferredCount > 0) {
    lines.push('', `_Note: ${inferredCount} inferred (AI) edge${inferredCount === 1 ? '' : 's'} omitted from hard facts._`);
  }
}
