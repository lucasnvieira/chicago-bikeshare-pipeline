// Testes do relatório (app/app.js) com um DOM mínimo, sem dependências.
// Rodar: node --test tests/app.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const APP = new URL("../app/", import.meta.url);
const fonte = (nome) => readFileSync(new URL(nome, APP), "utf8");

// Só o que app.js usa: criar elementos, atributos, filhos, texto e cliques.
class Elemento {
  constructor(tag) {
    this.tag = tag;
    this.attrs = {};
    this.children = [];
    this.texto = "";
    this.dataset = {};
    this.ouvintes = {};
  }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  appendChild(filho) { this.children.push(filho); return filho; }
  addEventListener(tipo, fn) { (this.ouvintes[tipo] ||= []).push(fn); }
  set textContent(v) { this.texto = v == null ? "" : String(v); }
  get textContent() { return this.texto + this.children.map((c) => c.textContent).join(""); }
  todos(tag) { return this.children.flatMap((c) => (c.tag === tag ? [c] : []).concat(c.todos(tag))); }
}

function renderiza(lang, prefereEscuro = false) {
  const html = new Elemento("html");
  html.lang = lang;
  const botao = new Elemento("button");
  const blocos = Object.fromEntries(["pendulo", "mapa-estacoes", "queda-grafico", "mensal", "tabela-capacidade"].map((id) => [id, new Elemento("div")]));
  const guardado = {};
  const ctx = {
    document: {
      documentElement: html,
      createElementNS: (_ns, tag) => new Elemento(tag),
      createElement: (tag) => new Elemento(tag),
      getElementById: (id) => blocos[id],
      querySelector: (sel) => (sel === "button.tema" ? botao : null),
    },
    matchMedia: () => ({ matches: prefereEscuro }),
    localStorage: { setItem: (k, v) => { guardado[k] = v; } },
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  vm.runInContext(fonte("data.js"), ctx);
  vm.runInContext(fonte("app.js"), ctx);
  return { ctx, html, botao, blocos, guardado, dados: ctx.BIKES };
}

const titulos = (bloco) => bloco.todos("title").map((t) => t.textContent);

for (const lang of ["pt-BR", "en"]) {
  test(`desenha o mapa, os três gráficos e a tabela com os dados publicados (${lang})`, () => {
    const { blocos, dados } = renderiza(lang);
    assert.equal(blocos.pendulo.todos("rect").length, dados.pendulum.length);
    assert.equal(dados.pendulum.length, 24);
    assert.equal(blocos["queda-grafico"].todos("circle").length, 2 * dados.dip.length);
    assert.equal(blocos.mensal.todos("polyline").length, 2);
    const linhas = blocos["tabela-capacidade"].todos("tr");
    assert.equal(linhas.length, dados.capacity.length);
    assert.deepEqual(linhas.map((tr) => tr.children[0].textContent), Array.from(dados.capacity, (r) => r.station));
    for (const svg of ["pendulo", "mapa-estacoes", "queda-grafico", "mensal"].map((id) => blocos[id].children[0])) {
      assert.equal(svg.attrs.role, "img");
      assert.ok(svg.attrs["aria-label"].length > 10);
    }
  });
}

test("mapa: só as três estações de Evanston ficam fora do recorte, e nenhuma cai 5 ou mais", () => {
  const { blocos, dados } = renderiza("pt-BR");
  const losangos = blocos["mapa-estacoes"].todos("path");
  const pontos = [...blocos["mapa-estacoes"].todos("circle"), ...losangos];
  assert.ok(losangos.length > 0 && losangos.every((p) => p.attrs.class === "estacao visible"));
  const conta = (grupo) => pontos.filter((p) => p.attrs.class === `estacao ${grupo}`).length;
  assert.equal(dados.stations.length - pontos.length, 3);
  for (const grupo of ["hidden", "visible"]) assert.equal(conta(grupo), dados.stations.filter((s) => s.group === grupo).length);
  assert.ok(titulos(blocos["mapa-estacoes"]).includes("Indiana Ave & Roosevelt Rd: ponto mais baixo −14,4, saldo no fim do dia −2,7"));
});

test("usa vírgula decimal e sinal de menos em português", () => {
  const { blocos } = renderiza("pt-BR");
  const dicas = titulos(blocos.pendulo);
  assert.equal(dicas[16], "16h: 10,5 chegadas, 39,8 saídas, saldo −29,3 por hora");
  assert.equal(dicas[7], "7h: 49,3 chegadas, 9,7 saídas, saldo +39,6 por hora");
  const primeira = blocos["tabela-capacidade"].todos("tr")[0].children.map((td) => td.textContent);
  assert.equal(primeira[0], "Ogden Ave & Chicago Ave");
  assert.equal(primeira[1], "7");
  assert.equal(primeira[3], "67,1%");
  assert.ok(titulos(blocos["queda-grafico"]).includes("Indiana Ave & Roosevelt Rd: ponto mais baixo −14,35 (39 vagas)"));
});

test("usa ponto decimal em inglês", () => {
  const { blocos } = renderiza("en");
  assert.equal(titulos(blocos.pendulo)[16], "16:00: 10.5 arrivals, 39.8 departures, net −29.3 per hour");
  assert.ok(titulos(blocos["queda-grafico"]).includes("Indiana Ave & Roosevelt Rd: lowest point −14.35 (39 docks)"));
});

test("escalas: marcas redondas dentro do intervalo dos dados", () => {
  const { ctx } = renderiza("pt-BR");
  const ticks = (a, b, n) => JSON.stringify(vm.runInContext(`niceTicks(${a}, ${b}, ${n})`, ctx));
  assert.equal(ticks(-29.3, 39.6, 5), "[-20,0,20]");
  assert.equal(ticks(-14.35, 0, 6), "[-10,-5,0]");
  assert.equal(ticks(0, 511048, 4), "[0,200000,400000]");
});

test("o botão de tema alterna e guarda a escolha", () => {
  const { html, botao, guardado } = renderiza("pt-BR");
  html.dataset.theme = "light";
  botao.ouvintes.click[0]();
  assert.equal(html.dataset.theme, "dark");
  assert.equal(guardado.theme, "dark");
  botao.ouvintes.click[0]();
  assert.equal(html.dataset.theme, "light");
});

test("saldo que arredonda para zero aparece sem sinal", () => {
  const { ctx, blocos } = renderiza("pt-BR");
  const dicas = titulos(blocos.pendulo);
  assert.equal(dicas[0], "0h: 0,4 chegadas, 0,4 saídas, saldo 0,0 por hora");
  assert.equal(dicas[2], "2h: 0,1 chegadas, 0,1 saídas, saldo 0,0 por hora");
  assert.equal(vm.runInContext("signed(-0.04)", ctx), "0,0");
  assert.equal(vm.runInContext("signed(-0.06)", ctx), "−0,1");
  assert.equal(vm.runInContext("num(-14.35, 2)", ctx), "−14,35");
  assert.equal(titulos(renderiza("en").blocos.pendulo)[0], "0:00: 0.4 arrivals, 0.4 departures, net 0.0 per hour");
});
