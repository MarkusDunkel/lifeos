/**
 * Import rules for the frontend (see docs/guardrails.md). Run: npm run depcruise.
 * A rule of the target architecture that does not hold yet is a ticket, never an exception here.
 * @type {import('dependency-cruiser').IConfiguration}
 */
module.exports = {
  forbidden: [
    {
      name: "no-circular",
      severity: "error",
      comment: "Modules must not import each other in a circle.",
      from: {},
      to: { circular: true },
    },
    {
      name: "no-unresolvable",
      severity: "error",
      comment: "Every import must resolve to a file or an installed package.",
      from: {},
      to: { couldNotResolve: true },
    },
    {
      name: "routes-not-imported",
      severity: "error",
      comment: "Pages (src/routes) do not import other pages; only the generated route tree does.",
      from: { path: "^src/", pathNot: "^src/routeTree\\.gen\\.ts$" },
      to: { path: "^src/routes/" },
    },
    {
      name: "ui-is-a-leaf",
      severity: "error",
      comment: "Building blocks in components/ui know nothing about pages, features or the shell.",
      from: { path: "^src/components/ui/" },
      to: { path: "^src/(routes|features|components/(?!ui/))" },
    },
    {
      name: "ui-through-index",
      severity: "error",
      comment: "Outside components/ui, building blocks are imported from components/ui (index.ts).",
      from: { path: "^src/", pathNot: "^src/components/ui/" },
      to: { path: "^src/components/ui/(?!index\\.ts$)" },
    },
  ],
  options: {
    doNotFollow: { path: "node_modules" },
    exclude: { path: "\\.test\\.tsx?$" },
    tsConfig: { fileName: "tsconfig.json" },
    tsPreCompilationDeps: true,
    enhancedResolveOptions: { exportsFields: ["exports"], conditionNames: ["import", "require", "node", "default"] },
  },
};
