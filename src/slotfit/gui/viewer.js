// The slotfit viewer (SPEC §9.3): shows the server-rendered SVG, pans and zooms it (wheel, drag, pinch), keeps the
// view across re-renders, shows a tooltip on hover with the feature's mates highlighted, and reports clicks.
// Shipped with the package: no CDN.
export default {
  template: `
    <div class="slotfit-viewer" style="position:relative;width:100%;height:100%;overflow:hidden;touch-action:none;
         background:#f8fafc;user-select:none"
         @wheel.prevent="onWheel" @pointerdown="onDown" @pointermove="onMove" @pointerup="onUp"
         @pointercancel="onUp" @pointerleave="onLeave">
      <div ref="stage" v-html="svg" style="width:100%;height:100%"></div>
      <div v-if="tip" class="slotfit-tip" :style="tipStyle">{{ tip }}</div>
    </div>`,
  props: {
    svg: String,
    tooltips: Object,
    mates: Object,
    picked: Array,
    fit_token: Number,
    focus: Array,
  },
  data() {
    return { view: null, base: null, tip: "", tipX: 0, tipY: 0, width: 0, hovered: "", pointers: {}, drag: null, moved: 0, downId: "", focusToken: 0 };
  },
  computed: {
    tipStyle() {
      const side = this.tipX > this.width * 0.6 ? `right:${this.width - this.tipX + 14}px` : `left:${this.tipX + 14}px`;
      return (
        `position:absolute;${side};top:${this.tipY + 14}px;background:#111827;color:#fff;` +
        "padding:4px 8px;border-radius:4px;font-size:12px;pointer-events:none;white-space:nowrap;z-index:10"
      );
    },
  },
  mounted() {
    this.apply();
  },
  updated() {
    this.apply();
  },
  watch: {
    fit_token() {
      // after the DOM has the new drawing (a new design arrives in the same update)
      this.$nextTick(() => {
        this.view = null;
        this.apply();
      });
    },
    focus(box) {
      // every update sends the array again: zoom only for a new request (its token, the fifth number)
      if (!box || box.length < 5 || box[4] === this.focusToken) return;
      this.focusToken = box[4];
      this.$nextTick(() => {
        const pad = Math.max(box[2], box[3]) * 0.6 + 5;
        this.view = { x: box[0] - pad, y: box[1] - pad, w: box[2] + 2 * pad, h: box[3] + 2 * pad };
        this.apply();
      });
    },
  },
  methods: {
    svgEl() {
      return this.$refs.stage ? this.$refs.stage.querySelector("svg") : null;
    },
    apply() {
      const svg = this.svgEl();
      if (!svg) return;
      svg.setAttribute("width", "100%");
      svg.setAttribute("height", "100%");
      const vb = (svg.getAttribute("data-base") || svg.getAttribute("viewBox")).split(/\s+/).map(Number);
      svg.setAttribute("data-base", vb.join(" "));
      const changed = !this.base || Math.abs(vb[2] - this.base[2]) > 0.5 * this.base[2] || Math.abs(vb[3] - this.base[3]) > 0.5 * this.base[3];
      if (!this.view || changed) this.view = { x: vb[0], y: vb[1], w: vb[2], h: vb[3] };
      this.base = vb;
      svg.setAttribute("viewBox", `${this.view.x} ${this.view.y} ${this.view.w} ${this.view.h}`);
      this.mark();
    },
    mark() {
      const svg = this.svgEl();
      if (!svg) return;
      svg.querySelectorAll(".mate, .picked").forEach((el) => el.classList.remove("mate", "picked"));
      const mates = (this.mates && this.mates[this.hovered]) || [];
      for (const id of mates) svg.querySelectorAll(`[data-id="${CSS.escape(id)}"]`).forEach((el) => el.classList.add("mate"));
      for (const id of this.picked || []) svg.querySelectorAll(`[data-id="${CSS.escape(id)}"]`).forEach((el) => el.classList.add("picked"));
    },
    toSvg(clientX, clientY) {
      const svg = this.svgEl();
      const pt = svg.createSVGPoint();
      pt.x = clientX;
      pt.y = clientY;
      return pt.matrixTransform(svg.getScreenCTM().inverse());
    },
    zoom(factor, clientX, clientY) {
      if (!this.view || !this.svgEl()) return;
      const p = this.toSvg(clientX, clientY);
      const v = this.view;
      this.view = { x: p.x - (p.x - v.x) * factor, y: p.y - (p.y - v.y) * factor, w: v.w * factor, h: v.h * factor };
      this.apply();
    },
    onWheel(e) {
      this.zoom(e.deltaY > 0 ? 1.15 : 1 / 1.15, e.clientX, e.clientY);
    },
    idAt(target) {
      const el = target && target.closest ? target.closest("[data-id]") : null;
      return el ? el.getAttribute("data-id") : "";
    },
    onDown(e) {
      this.pointers[e.pointerId] = { x: e.clientX, y: e.clientY };
      this.drag = { x: e.clientX, y: e.clientY, view: { ...this.view } };
      this.moved = 0;
      this.downId = this.idAt(e.target); // the element under the pointer (pointer capture retargets later events)
      e.currentTarget.setPointerCapture(e.pointerId);
    },
    onMove(e) {
      const ids = Object.keys(this.pointers);
      if (ids.length === 2 && this.pointers[e.pointerId]) {
        const [a, b] = ids.map((k) => this.pointers[k]);
        const before = Math.hypot(a.x - b.x, a.y - b.y);
        this.pointers[e.pointerId] = { x: e.clientX, y: e.clientY };
        const [c, d] = ids.map((k) => this.pointers[k]);
        const after = Math.hypot(c.x - d.x, c.y - d.y);
        if (before > 0 && after > 0) this.zoom(before / after, (c.x + d.x) / 2, (c.y + d.y) / 2);
        this.moved += 10;
        return;
      }
      if (this.drag && this.pointers[e.pointerId]) {
        const svg = this.svgEl();
        const scale = svg ? svg.getScreenCTM().a : 1;
        const dx = (e.clientX - this.drag.x) / scale;
        const dy = (e.clientY - this.drag.y) / scale;
        this.moved = Math.max(this.moved, Math.abs(e.clientX - this.drag.x) + Math.abs(e.clientY - this.drag.y));
        if (this.moved > 3) {
          this.view = { ...this.drag.view, x: this.drag.view.x - dx, y: this.drag.view.y - dy };
          this.apply();
          this.tip = "";
        }
        return;
      }
      const id = this.idAt(e.target);
      const rect = this.$el.getBoundingClientRect();
      this.tipX = e.clientX - rect.left;
      this.tipY = e.clientY - rect.top;
      this.width = rect.width;
      this.tip = (this.tooltips && this.tooltips[id]) || "";
      if (id !== this.hovered) {
        this.hovered = id;
        this.mark();
        this.$emit("hover", id);
      }
    },
    onUp(e) {
      const click = this.drag && this.moved <= 3 && Object.keys(this.pointers).length === 1;
      delete this.pointers[e.pointerId];
      if (click) this.$emit("select", this.downId);
      if (!Object.keys(this.pointers).length) this.drag = null;
    },
    onLeave() {
      this.tip = "";
      if (this.hovered) {
        this.hovered = "";
        this.mark();
        this.$emit("hover", "");
      }
    },
  },
};
