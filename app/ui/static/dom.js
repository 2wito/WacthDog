// All text is inserted with textContent, never as HTML.

export const $ = (id) => document.getElementById(id);

export function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

export function setText(node, text) {
  // Unchanged text is left alone, so screen readers do not repeat it.
  if (node.textContent !== text) node.textContent = text;
}

/** Update a list in place, so focus and half-finished clicks survive. */
export function syncList(container, nodes, items, idOf, create, update) {
  const wanted = new Set(items.map(idOf));
  const focused = document.activeElement;
  for (const [id, node] of nodes) {
    if (!wanted.has(id)) {
      node.remove();
      nodes.delete(id);
    }
  }
  items.forEach((item, index) => {
    const id = idOf(item);
    if (!nodes.has(id)) nodes.set(id, create(item));
    const node = nodes.get(id);
    if (container.children[index] !== node) {
      container.insertBefore(node, container.children[index] ?? null);
    }
    update(node, item);
  });
  // Moving a node drops its focus.
  if (container.contains(focused)) focused.focus({ preventScroll: true });
}

/** Replace the options, keeping the current choice even if it is gone. */
export function setOptions(select, options) {
  const chosen = select.value;
  const all = new Map(options);
  if (chosen && !all.has(chosen)) all.set(chosen, chosen);
  const wanted = JSON.stringify([...all]);
  if (select.dataset.options === wanted) return;
  select.dataset.options = wanted;
  const nodes = [...all].map(([value, label]) => new Option(label, value));
  select.replaceChildren(select.options[0], ...nodes);
  select.value = chosen;
}

/** Ask for a second click before doing something that cannot be undone. */
export function confirmTwice(button, question, action) {
  const label = button.textContent;
  let timer;
  const reset = () => {
    clearTimeout(timer);
    button.classList.remove("confirming");
    button.textContent = label;
  };
  button.addEventListener("click", () => {
    if (button.classList.contains("confirming")) {
      reset();
      action();
      return;
    }
    button.classList.add("confirming");
    button.textContent = question;
    timer = setTimeout(reset, 4000);
  });
  return reset;
}
