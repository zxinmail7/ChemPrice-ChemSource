/* ============================================================================
   ChemProcure · 前端组件库（Vue 3 全局组件 + 图标集）
   用法：app.use(CpUI) 之后可直接使用 <cp-icon> <cp-card> <cp-stat> 等标签
   ========================================================================== */

/* ------------------------------ 图标集（Lucide 风格） ------------------------------ */
const CP_ICONS = {
  chat: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
  file: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v5h6"/><path d="M16 13H8"/><path d="M16 17H8"/><path d="M10 9H8"/>',
  scale: '<path d="m16 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z"/><path d="m2 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z"/><path d="M7 21h10"/><path d="M12 3v18"/><path d="M3 7h2c2 0 5-1 7-2 2 1 5 2 7 2h2"/>',
  trend: '<path d="M16 7h6v6"/><path d="m22 7-8.5 8.5-5-5L2 17"/>',
  database: '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14a9 3 0 0 0 18 0V5"/><path d="M3 12a9 3 0 0 0 18 0"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/>',
  settings: '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
  help: '<circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><path d="M12 17h.01"/>',
  bell: '<path d="M10.27 21a2 2 0 0 0 3.46 0"/><path d="M3.26 15.33A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.67C19.41 13.96 18 12.5 18 8A6 6 0 0 0 6 8c0 4.5-1.41 5.96-2.74 7.33"/>',
  search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
  chevronRight: '<path d="m9 18 6-6-6-6"/>',
  chevronDown: '<path d="m6 9 6 6 6-6"/>',
  arrowUpRight: '<path d="M7 7h10v10"/><path d="M7 17 17 7"/>',
  arrowUp: '<path d="m5 12 7-7 7 7"/><path d="M12 19V5"/>',
  arrowDown: '<path d="M12 5v14"/><path d="m19 12-7 7-7-7"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  sparkles: '<path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3Z"/><path d="M5 3v4"/><path d="M3 5h4"/><path d="M19 17v4"/><path d="M17 19h4"/>',
  plus: '<path d="M5 12h14"/><path d="M12 5v14"/>',
  trash: '<path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><path d="M10 11v6"/><path d="M14 11v6"/>',
  clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
  shield: '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/><path d="m9 12 2 2 4-4"/>',
  mapPin: '<path d="M20 10c0 4.99-5.54 10.19-7.4 11.8a1 1 0 0 1-1.2 0C9.54 20.19 4 14.99 4 10a8 8 0 0 1 16 0"/><circle cx="12" cy="10" r="3"/>',
  factory: '<path d="M2 20a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8l-7 5V8l-7 5V4a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2z"/>',
  chart: '<path d="M3 3v18h18"/><path d="M18 17V9"/><path d="M13 17V5"/><path d="M8 17v-3"/>',
  download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5"/><path d="M12 15V3"/>',
  filter: '<path d="M22 3H2l8 9.46V19l4 2v-8.54z"/>',
  x: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  package: '<path d="m7.5 4.27 9 5.15"/><path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5"/><path d="M12 22V12"/>',
  flask: '<path d="M10 2v7.31"/><path d="M14 9.3V2"/><path d="M8.5 2h7"/><path d="M14 9.3a6.5 6.5 0 1 1-4 0"/><path d="M5.58 16.5h12.85"/>',
  cpu: '<rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M15 2v2"/><path d="M15 20v2"/><path d="M2 15h2"/><path d="M2 9h2"/><path d="M20 15h2"/><path d="M20 9h2"/><path d="M9 2v2"/><path d="M9 20v2"/>',
  layers: '<path d="M12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z"/><path d="m22 12.5-9.17 4.17a2 2 0 0 1-1.66 0L2 12.5"/><path d="m22 17.5-9.17 4.17a2 2 0 0 1-1.66 0L2 17.5"/>',
  bulb: '<path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/><path d="M9 18h6"/><path d="M10 22h4"/>',
  inbox: '<path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>',
  list: '<path d="M8 6h13"/><path d="M8 12h13"/><path d="M8 18h13"/><path d="M3 6h.01"/><path d="M3 12h.01"/><path d="M3 18h.01"/>',
  send: '<path d="M14.5 4.5 21 3l-1.5 6.5"/><path d="M21 3 10 14"/><path d="M21 3 14 21l-4-7-7-4z"/>',
  refresh: '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/>',
  activity: '<path d="M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2"/>',
  book: '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H19a1 1 0 0 1 1 1v18a1 1 0 0 1-1 1H6.5a1 1 0 0 1 0-5H20"/>',
  target: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
  wallet: '<path d="M19 7V4a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v4h-3a2 2 0 0 0 0 4h3a1 1 0 0 0 1-1v-2a1 1 0 0 0-1-1"/><path d="M3 5v14a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1v-4"/>',
};

/* ------------------------------ 组件定义 ------------------------------ */
const CpIcon = {
  name: 'cp-icon',
  props: { name: { type: String, required: true }, size: { type: [Number, String], default: 16 } },
  computed: { paths() { return CP_ICONS[this.name] || CP_ICONS.activity; } },
  template: `<svg :width="size" :height="size" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" v-html="paths"></svg>`,
};

const CpPageHead = {
  name: 'cp-pagehead',
  props: { title: String, sub: String },
  template: `
    <div class="cp-pagehead">
      <div>
        <h1>{{ title }}</h1>
        <div v-if="sub" class="sub">{{ sub }}</div>
      </div>
      <div class="cp-pagehead-tools"><slot></slot></div>
    </div>`,
};

const CpCard = {
  name: 'cp-card',
  props: { title: String, sub: String, tight: Boolean, flush: Boolean },
  template: `
    <section class="cp-card">
      <div class="cp-card-hd">
        <div>
          <h3 class="cp-card-title">{{ title }}</h3>
          <div v-if="sub" class="cp-card-sub">{{ sub }}</div>
        </div>
        <div class="cp-card-tools"><slot name="tools"></slot></div>
      </div>
      <div class="cp-card-bd" :class="{ tight: tight, flush: flush }"><slot></slot></div>
      <div v-if="$slots.foot" class="cp-card-ft"><slot name="foot"></slot></div>
    </section>`,
};

const CpStat = {
  name: 'cp-stat',
  props: {
    label: String,
    value: [String, Number],
    unit: String,
    icon: { type: String, default: 'activity' },
    tone: { type: String, default: 'accent' },
    delta: { type: [String, Number], default: null },
    deltaType: { type: String, default: 'flat' },
    sub: String,
    spark: { type: Array, default: null },
  },
  template: `
    <div class="cp-stat">
      <div class="cp-stat-top">
        <span class="cp-ibadge" :class="'tone-' + tone"><cp-icon :name="icon" :size="14"/></span>
        <span class="cp-stat-label">{{ label }}</span>
      </div>
      <div class="cp-stat-value">{{ value }}<span v-if="unit" class="cp-stat-unit">{{ unit }}</span></div>
      <div class="cp-stat-foot">
        <span v-if="delta !== null && delta !== ''" class="cp-delta" :class="'is-' + deltaType">
          <cp-icon v-if="deltaType === 'up'" name="arrowUp" :size="11"/>
          <cp-icon v-if="deltaType === 'down'" name="arrowDown" :size="11"/>
          {{ delta }}
        </span>
        <span v-if="sub" class="cp-stat-sub">{{ sub }}</span>
        <span v-if="spark" class="cp-stat-spark">
          <i v-for="(s, i) in spark" :key="i" :class="{ on: s }"></i>
        </span>
      </div>
    </div>`,
};

const CpTag = {
  name: 'cp-tag',
  props: { tone: { type: String, default: '' }, dot: String },
  template: `<span class="cp-tag" :class="tone"><span v-if="dot" class="cp-dot" :style="{ background: dot }"></span><slot></slot></span>`,
};

const CpMeter = {
  name: 'cp-meter',
  props: { value: { type: Number, default: 0 }, color: String, tall: Boolean },
  template: `<div class="cp-meter" :class="{ tall: tall }"><i :style="{ width: Math.max(0, Math.min(100, value)) + '%', background: color || 'var(--cp-accent)' }"></i></div>`,
};

const CpSquares = {
  name: 'cp-squares',
  props: { total: { type: Number, default: 10 }, filled: { type: Number, default: 0 }, small: Boolean },
  template: `
    <span class="cp-squares" :class="{ sm: small }">
      <i v-for="i in total" :key="i" :class="{ on: i <= filled }"></i>
    </span>`,
};

const CpKv = {
  name: 'cp-kv',
  props: { label: String },
  template: `<div class="cp-kv"><span class="k">{{ label }}</span><span class="v"><slot></slot></span></div>`,
};

const CpCallout = {
  name: 'cp-callout',
  props: { icon: { type: String, default: 'sparkles' }, tone: { type: String, default: '' } },
  template: `<div class="cp-callout" :class="tone"><cp-icon :name="icon" :size="14"/><div><slot></slot></div></div>`,
};

const CpEmpty = {
  name: 'cp-empty',
  props: { title: { type: String, default: '暂无数据' }, sub: String, icon: { type: String, default: 'inbox' } },
  template: `
    <div class="cp-empty">
      <cp-icon :name="icon" :size="22"/>
      <div class="t">{{ title }}</div>
      <div v-if="sub" class="s">{{ sub }}</div>
    </div>`,
};

const CpTable = {
  name: 'cp-table',
  props: {
    columns: { type: Array, default: () => [] },
    rows: { type: Array, default: () => [] },
    scroll: Boolean,
    emptyTitle: { type: String, default: '暂无数据' },
    emptySub: String,
  },
  template: `
    <div class="cp-table-wrap" :class="{ 'cp-table-scroll': scroll }">
      <table class="cp-table">
        <thead>
          <tr>
            <th v-for="c in columns" :key="c.prop"
                :style="{ width: c.width, textAlign: c.align || 'left' }">{{ c.label }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(row, i) in rows" :key="i">
            <template v-if="$slots.row">
              <slot name="row" :row="row" :index="i"></slot>
            </template>
            <template v-else>
              <td v-for="c in columns" :key="c.prop" :style="{ textAlign: c.align || 'left' }">{{ row[c.prop] }}</td>
            </template>
          </tr>
        </tbody>
      </table>
      <cp-empty v-if="!rows || rows.length === 0" :title="emptyTitle" :sub="emptySub"/>
    </div>`,
};

const CpField = {
  name: 'cp-field',
  props: { label: String, hint: String },
  template: `
    <div class="cp-field">
      <label v-if="label">{{ label }}</label>
      <slot></slot>
      <span v-if="hint" class="hint">{{ hint }}</span>
    </div>`,
};

/* ------------------------------ 安装 ------------------------------ */
const CpUI = {
  install(app) {
    app.component('cp-icon', CpIcon);
    app.component('cp-pagehead', CpPageHead);
    app.component('cp-card', CpCard);
    app.component('cp-stat', CpStat);
    app.component('cp-tag', CpTag);
    app.component('cp-meter', CpMeter);
    app.component('cp-squares', CpSquares);
    app.component('cp-kv', CpKv);
    app.component('cp-callout', CpCallout);
    app.component('cp-empty', CpEmpty);
    app.component('cp-table', CpTable);
    app.component('cp-field', CpField);
  },
};

if (typeof window !== 'undefined') window.CP_UI = { CpUI, CP_ICONS };
