// Hand-written ESM frontend (no build step). @decky/rollup maps react -> window.SP_REACT and
// @decky/ui -> window.DFL; both are looked up lazily and optional, so a Decky release that changes
// them shows a plain panel instead of failing to load. No backend calls, no private loader API.
const TITLE = 'LeGo1 RGB Restore';
const LINES = [
  'Active. After each wake it restores the joystick ring brightness you had before sleep.',
  'Change lighting in Steam Settings > Customization as usual.',
];

function el(type, props, ...children) {
  const React = window.SP_REACT;
  return React ? React.createElement(type, props, ...children) : null;
}

function Content() {
  const DFL = window.DFL || {};
  const Section = DFL.PanelSection || 'div';
  const Row = DFL.PanelSectionRow || 'div';
  return el(Section, { title: TITLE }, ...LINES.map((text, i) => el(Row, { key: i }, el('div', null, text))));
}

export default function () {
  const DFL = window.DFL || {};
  return {
    name: TITLE,
    titleView: el('div', { className: DFL.staticClasses ? DFL.staticClasses.Title : undefined }, TITLE),
    content: el(Content, null),
    icon: el('span', null, '\u25CE'),
    onDismount() {},
  };
}
