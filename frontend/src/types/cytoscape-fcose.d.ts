/**
 * cytoscape-fcose ships no type declarations of its own.
 *
 * It is used for one thing only - a force layout that measures a node's
 * label as part of the node (`nodeDimensionsIncludeLabels`), which is
 * what stops role names from being drawn on top of one another. The
 * options object goes to cytoscape's own `layout()`, so nothing here
 * needs to describe the options.
 */
declare module "cytoscape-fcose" {
  import type cytoscape from "cytoscape"
  const ext: cytoscape.Ext
  export default ext
}
