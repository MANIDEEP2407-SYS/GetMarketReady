"use client";

import "@xyflow/react/dist/style.css";

import {
  Background,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
  type ReactFlowInstance,
} from "@xyflow/react";
import { useEffect, useMemo, useRef, useState } from "react";

import { EvidenceDetails } from "@/components/evidence";
import { Badge } from "@/components/ui";
import { componentKindLabel, edgeKindLabel } from "@/lib/labels";
import type { ArchitectureMap, ComponentKind, MapComponent, MapEdge } from "@/lib/types";

const COLUMN: Record<ComponentKind, number> = { page: 0, service: 1, endpoint: 2, datastore: 3, external: 3 };
const COLUMN_WIDTH = 260;
const ROW_HEIGHT = 74;
const NODE_WIDTH = 208;
const NODE_HEIGHT = 60;
const kindColour: Record<ComponentKind, string> = {
  page: "var(--color-product)",
  service: "var(--color-muted)",
  endpoint: "var(--color-network)",
  datastore: "var(--color-functional)",
  external: "var(--color-security)",
};

type Selection = { type: "component"; item: MapComponent } | { type: "edge"; item: MapEdge } | null;
type ComponentNode = Node<{ component: MapComponent }, "component">;

function ComponentCard({ data, selected }: NodeProps<ComponentNode>) {
  const { component } = data;
  return (
    <div
      className="h-full w-full rounded-md border bg-raised px-3 py-2 text-left"
      style={{ borderColor: selected ? "var(--color-accent)" : "var(--color-line)", borderLeft: `4px solid ${kindColour[component.kind]}` }}
    >
      <Handle type="target" position={Position.Left} className="!border-0 !bg-line-strong" />
      <p className="text-[11px] tracking-wide text-muted uppercase">{componentKindLabel[component.kind]}</p>
      <p className="truncate font-mono text-xs text-ink" title={component.name}>
        {component.name}
      </p>
      {component.service && component.kind !== "service" && (
        <p className="truncate text-[11px] text-muted">{component.service}</p>
      )}
      <Handle type="source" position={Position.Right} className="!border-0 !bg-line-strong" />
    </div>
  );
}

const nodeTypes = { component: ComponentCard };

function layout(map: ArchitectureMap): { nodes: ComponentNode[]; edges: Edge[] } {
  const columns: MapComponent[][] = [[], [], [], []];
  for (const component of map.components) columns[COLUMN[component.kind]].push(component);
  const nodes = columns.flatMap((items, column) =>
    items
      .sort((a, b) => (a.kind + (a.service ?? "") + a.name).localeCompare(b.kind + (b.service ?? "") + b.name))
      .map((component, row) => ({
        id: component.id,
        type: "component" as const,
        position: { x: column * COLUMN_WIDTH, y: row * ROW_HEIGHT },
        // Known sizes let the first fit-to-view be correct before the cards are measured.
        width: NODE_WIDTH,
        height: NODE_HEIGHT,
        data: { component },
        ariaLabel: `${componentKindLabel[component.kind]} ${component.name}`,
      })),
  );
  const edges = map.edges.map((edge) => ({
    id: edge.id,
    source: edge.source_id,
    target: edge.target_id,
    markerEnd: { type: MarkerType.ArrowClosed, color: "var(--color-line-strong)" },
    style: { stroke: "var(--color-line-strong)", strokeDasharray: edge.observed === "static" ? "5 4" : undefined },
  }));
  return { nodes, edges };
}

export function ArchitectureMapView({
  map,
  descriptions,
}: {
  map: ArchitectureMap;
  descriptions: Record<string, string>;
}) {
  const { nodes, edges } = useMemo(() => layout(map), [map]);
  const [selection, setSelection] = useState<Selection>(null);
  const byId = useMemo(() => new Map(map.components.map((c) => [c.id, c])), [map]);
  const rows = Math.max(...[0, 1, 2, 3].map((c) => nodes.filter((n) => n.position.x === c * COLUMN_WIDTH).length), 1);
  const contentWidth = Math.max(0, ...nodes.map((n) => n.position.x)) + NODE_WIDTH;
  const contentHeight = (rows - 1) * ROW_HEIGHT + NODE_HEIGHT;
  const frame = useRef<HTMLDivElement>(null);
  const [flow, setFlow] = useState<ReactFlowInstance<ComponentNode, Edge> | null>(null);

  // The layout is a fixed grid of known size, so the view is computed rather than measured.
  useEffect(() => {
    const element = frame.current;
    if (!flow || !element) return;
    const fit = () => {
      const { width, height } = element.getBoundingClientRect();
      const zoom = Math.max(0.2, Math.min(1, (width - 32) / contentWidth, (height - 32) / contentHeight));
      flow.setViewport({ x: (width - contentWidth * zoom) / 2, y: (height - contentHeight * zoom) / 2, zoom });
    };
    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(element);
    return () => observer.disconnect();
  }, [flow, contentWidth, contentHeight]);

  return (
    <div className="grid grid-cols-1 gap-4 2xl:grid-cols-[minmax(0,1fr)_22rem]">
      <figure className="min-w-0">
        <div
          ref={frame}
          className="rounded-md border border-line bg-ground"
          style={{
            // Never taller than the diagram needs at the frame's width, so narrow screens get no empty band.
            height: `min(${Math.min(720, Math.max(300, rows * ROW_HEIGHT + 60))}px, calc(${((contentHeight / contentWidth) * 100).toFixed(1)}vw + 96px))`,
          }}
        >
          <ReactFlow
            nodes={nodes}
            edges={edges}
            nodeTypes={nodeTypes}
            colorMode="dark"
            onInit={setFlow}
            // The wheel scrolls the page; zoom with the controls or a pinch.
            zoomOnScroll={false}
            preventScrolling={false}
            minZoom={0.2}
            nodesDraggable={false}
            nodesConnectable={false}
            onNodeClick={(_, node) => setSelection({ type: "component", item: byId.get(node.id)! })}
            onEdgeClick={(_, edge) =>
              setSelection({ type: "edge", item: map.edges.find((e) => e.id === edge.id)! })
            }
            onPaneClick={() => setSelection(null)}
          >
            <Background color="var(--color-line)" gap={24} />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
        <figcaption className="mt-2 text-sm text-muted">
          Columns, left to right: pages, services, endpoints, then datastores and third parties. Dashed lines were
          found in source code, not observed in traffic. Select an item to see the lines that show it; the tables
          below list the same information.
        </figcaption>
      </figure>

      <aside aria-label="Selected item" className="min-w-0 rounded-md border border-line bg-raised p-4">
        {selection === null ? (
          <p className="text-sm text-muted">Select a component or connection to see its evidence.</p>
        ) : selection.type === "component" ? (
          <div className="space-y-3">
            <div>
              <Badge>{componentKindLabel[selection.item.kind]}</Badge>
              <h3 className="mt-2 font-mono text-sm wrap-anywhere">{selection.item.name}</h3>
              {selection.item.service && <p className="text-xs text-muted">{selection.item.service}</p>}
            </div>
            {descriptions[selection.item.id] && (
              <p className="border-l-2 border-line-strong pl-3 text-sm">
                {descriptions[selection.item.id]}
                <span className="mt-1 block text-xs text-muted">Written by a language model; not evidence.</span>
              </p>
            )}
            <EvidenceDetails evidence={map.evidence[selection.item.evidence_id]} />
          </div>
        ) : (
          <div className="space-y-3">
            <h3 className="text-sm wrap-anywhere">
              <span className="font-mono">{byId.get(selection.item.source_id)?.name}</span>{" "}
              {edgeKindLabel[selection.item.kind]}{" "}
              <span className="font-mono">{byId.get(selection.item.target_id)?.name}</span>
            </h3>
            <EvidenceDetails evidence={map.evidence[selection.item.evidence_id]} />
          </div>
        )}
      </aside>
    </div>
  );
}
