interface MarkdownNode {
  type: string;
  children?: MarkdownNode[];
  url?: string;
  identifier?: string;
  value?: string;
  position?: { start: { offset?: number } };
}

function walk(node: MarkdownNode, visit: (child: MarkdownNode) => void) {
  visit(node);
  if (node.type !== 'blockquote') node.children?.forEach(child => walk(child, visit));
}

function outputPath(url: string) {
  if (!/^(?:\.\/|\/)?output\//.test(url)) return;
  try {
    const path = decodeURIComponent(url).replace(/^(?:\.\/|\/)/, '');
    if (!/[?#\\]/.test(path) && !path.split('/').includes('..')) return path;
  } catch { /* A malformed URL cannot identify an executor output. */ }
}

function extension(path: string) {
  return /\.([a-z\d_-]+)$/i.exec(path)?.[1].toLowerCase();
}

/** Old answers may contain both an executor-local filename and the appended object download. */
export function remarkAssistantOutputLinks() {
  return (tree: MarkdownNode) => {
    const definitions = new Map<string, string>();
    walk(tree, node => {
      if (node.type === 'definition' && node.identifier && node.url && !definitions.has(node.identifier)) {
        definitions.set(node.identifier, node.url);
      }
    });
    const local = new Map<MarkdownNode, string>();
    const downloads = new Map<MarkdownNode, string>();
    walk(tree, node => {
      const url = node.type === 'link' ? node.url
        : node.type === 'linkReference' ? definitions.get(node.identifier ?? '') : undefined;
      if (!url) return;
      const path = outputPath(url);
      if (path) local.set(node, path);
      else if (/^\/tmp-dir\/[a-f\d]{32}\.[a-z\d_-]+\?/i.test(url) &&
        new URLSearchParams(url.slice(url.indexOf('?') + 1)).get('X-Amz-Signature')) downloads.set(node, url);
    });
    if (!local.size) return;

    // Only the server's standalone download paragraph may be folded into an alias.
    // Never guess which opaque object a filename names when a format occurs twice.
    const folded = new Set<MarkdownNode>();
    for (const paragraph of tree.children ?? []) {
      if (paragraph.type !== 'paragraph' || paragraph.children?.length !== 1) continue;
      const link = paragraph.children[0];
      const url = downloads.get(link);
      if (!url) continue;
      const suffix = extension(url.split('?')[0]);
      if (!suffix) continue;
      const label = suffix === 'docx' ? '下载 Word 文档' : `下载${suffix.toUpperCase()}文件`;
      if (link.type !== 'link' || link.children?.length !== 1 || link.children[0].type !== 'text' || link.children[0].value !== label) continue;
      const aliases = [...local].filter(([, path]) => extension(path) === suffix);
      if (!aliases.length || new Set(aliases.map(([, path]) => path)).size !== 1) continue;
      if ([...downloads.values()].filter(target => extension(target.split('?')[0]) === suffix).length !== 1) continue;
      const [alias] = aliases[0];
      if ((alias.position?.start.offset ?? Infinity) >= (link.position?.start.offset ?? 0)) continue;
      alias.type = 'link';
      alias.url = url;
      local.delete(alias);
      folded.add(paragraph);
    }
    if (tree.children) tree.children = tree.children.filter(child => !folded.has(child));
    walk(tree, node => {
      if (node.type !== 'blockquote' && node.children) {
        node.children = node.children.flatMap(child => local.has(child) ? child.children ?? [] : [child]);
      }
    });
  };
}
