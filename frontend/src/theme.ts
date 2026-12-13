import type { EdgeKind, EventStatus } from './types'

// One palette for every view (graph, legend, inspector, metrics).
// Hypha palette: healthy roots are ivory on night blue; the error is a yellow slime-mould bloom spreading through them.
// Semantics stay those of the spec (pending/validated/unknown/suspect/propagated/root/intervened); only the hues are natural.
export const STATUS_COLOR: Record<EventStatus, string> = {
  pending: '#5C6488', // raíz dormida (no ejecutado)
  validated: '#8FD9A8', // musgo: validado
  unknown: '#D9D4BC', // marfil: raíz sana sin evidencia
  suspect: '#E8DC8C', // bruma amarilla: potencialmente afectado
  propagated: '#F5C518', // hifa amarilla: propagó el error
  root_candidate: '#FF9F2E', // floración ámbar: causa raíz candidata
  root_confirmed: '#FF7A1A', // floración ámbar intensa: causa raíz confirmada
  intervened: '#B9A6FF', // lila: intervenido en replay
}

export const STATUS_LABEL: Record<EventStatus, string> = {
  pending: 'Pendiente / no ejecutado',
  validated: 'Validado',
  unknown: 'Sin evidencia suficiente',
  suspect: 'Potencialmente afectado',
  propagated: 'Propagó error confirmado',
  root_candidate: 'Causa raíz candidata',
  root_confirmed: 'Causa raíz confirmada',
  intervened: 'Intervenido en replay',
}

export const EDGE_STYLE: Record<EdgeKind, { stroke: string; strokeDasharray?: string; strokeWidth: number }> = {
  causal: { stroke: 'rgba(217, 212, 188, 0.35)', strokeWidth: 2 },
  potential: { stroke: '#E8DC8C', strokeDasharray: '2 6', strokeWidth: 2 },
  confirmed: { stroke: '#F5C518', strokeWidth: 4 },
}

// Stable color per agent (lane header, node accent, narration). Status colors stay reserved for error states.
// Muted, natural agent tints so they never compete with the yellow bloom.
const AGENT_PALETTE = ['#9FB8E8', '#9ED2C0', '#D8A7C4', '#C9B98F', '#B3A8E0', '#8FC7D4', '#D9A39B', '#B5CC8E']
export const agentColor = (agentId: string, agents: string[]) =>
  AGENT_PALETTE[Math.max(0, agents.indexOf(agentId)) % AGENT_PALETTE.length]
