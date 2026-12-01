/**
 * La géométrie de la constellation, sans DOM et sans `chrome`.
 *
 * C'est l'intérêt de l'avoir sortie de `page-ui.js` : on lui donne des
 * effectifs, elle rend des positions. Les contrôles montés
 * (`constellation.test.mjs`) vérifient que l'interface réelle utilise bien ce
 * calcul ; ceux-ci vérifient le calcul lui-même, composition par composition —
 * y compris celles qu'un montage ne produit qu'au prix d'un scénario complet.
 *
 * Les deux défauts de géométrie de la 1.7.3 vivaient tous les deux dans une
 * composition que les tests ne visitaient pas. D'où la table ci-dessous.
 */
import test from "node:test";
import assert from "node:assert/strict";

import { loadContentScripts } from "./helpers/fake-dom.mjs";

// `chrome: null` est l'assertion la plus courte qui tienne : ce module ne
// touche ni l'extension, ni le document. Il lèverait ici s'il le faisait.
const { window } = loadContentScripts({ files: ["content/constellation.js"], chrome: null });
const geo = window.__mkCompanionConstellation;

const DESKTOP = { width: 1440, height: 900 };
const inner = (count) => ({ count, diameter: geo.FAB_DIAMETER });
const outer = (count) => ({ count, diameter: geo.FAB_DIAMETER_OUTER });

// Le module tourne dans un contexte `vm` : ses tableaux ont un autre
// `Array.prototype`, et `assert.deepEqual` compare les prototypes. On recopie
// donc dans un tableau de ce realm-ci avant toute comparaison.
const places = (rings, viewport) => [...geo.places(rings, viewport)];

const angle = (p) => (Math.atan2(-p.y, p.x) * 180) / Math.PI;
const radius = (p) => Math.hypot(p.x, p.y);
const gap = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

/** Les trois compositions que `composeRings()` peut réellement produire. */
const COMPOSITIONS = [
  { label: "simplifié (2 + 3)", rings: [inner(2), outer(3)] },
  { label: "expert (4 + 3)", rings: [inner(4), outer(3)] },
  { label: "expert, tomes coupés (3 + 3)", rings: [inner(3), outer(3)] },
];

/**
 * Les angles attendus, au demi-degré près : `places` arrondit x et y au pixel,
 * ce qui déplace l'angle de quelques dixièmes. C'est l'arrondi d'affichage, pas
 * la fenêtre angulaire, qui est en jeu.
 */
function assertAngles(spots, expected) {
  assert.equal(spots.length, expected.length);
  spots.forEach((spot, i) => {
    const got = angle(spot);
    assert.ok(
      Math.abs(got - expected[i]) < 0.5,
      `disque ${i} à ${got.toFixed(2)}°, attendu ${expected[i]}°`
    );
  });
}

/** Découpe le tableau plat rendu par `places` en une liste par couronne. */
function byRing(rings, spots) {
  const out = [];
  let i = 0;
  for (const ring of rings) {
    out.push(spots.slice(i, i + ring.count).map((spot) => ({ ...spot, diameter: ring.diameter })));
    i += ring.count;
  }
  return out;
}

for (const { label, rings } of COMPOSITIONS) {
  test(`aucun disque n'en chevauche un autre — ${label}`, () => {
    const spots = byRing(rings, places(rings, DESKTOP)).flat();
    assert.equal(
      spots.length,
      rings.reduce((n, r) => n + r.count, 0)
    );

    for (let i = 0; i < spots.length; i += 1) {
      for (let j = i + 1; j < spots.length; j += 1) {
        const need = spots[i].diameter / 2 + spots[j].diameter / 2;
        const got = gap(spots[i], spots[j]);
        assert.ok(got >= need, `chevauchement de ${(need - got).toFixed(1)} px`);
      }
    }
  });

  test(`tout reste dans l'arc, au-dessus et à gauche du logo — ${label}`, () => {
    // Le logo est ancré en bas à droite. La fenêtre la plus large de la table
    // est [93°, 178°] : rien ne doit s'en échapper, et surtout rien ne doit
    // passer sous l'horizontale — c'est le défaut de BF211.
    for (const spot of places(rings, DESKTOP)) {
      assert.ok(spot.x <= 0, `part vers la droite (x=${spot.x})`);
      assert.ok(spot.y <= 0, `part vers le bas (y=${spot.y})`);
      const a = angle(spot);
      assert.ok(a >= 93 && a <= 178, `sort de l'arc (${a.toFixed(1)}°)`);
    }
  });

  test(`le logo reste dégagé — ${label}`, () => {
    // Le logo fait 56 px : un disque posé trop près le recouvrirait.
    const spots = byRing(rings, places(rings, DESKTOP)).flat();
    for (const spot of spots) {
      assert.ok(radius(spot) >= 28 + spot.diameter / 2, `empiète sur le logo`);
    }
  });

  test(`aucune couronne ne partage un rayon avec l'autre — ${label}`, () => {
    // Deux disques sur le même rayon se lisent comme un seul objet mal placé.
    const [ringA, ringB] = byRing(rings, places(rings, DESKTOP));
    for (const b of ringB) {
      assert.ok(
        ringA.every((a) => Math.abs(angle(a) - angle(b)) > 4),
        `un raccourci est aligné sur une action (${angle(b).toFixed(1)}°)`
      );
    }
  });

  test(`la couronne extérieure est bien plus loin — ${label}`, () => {
    const [ringA, ringB] = byRing(rings, places(rings, DESKTOP));
    assert.ok(
      Math.min(...ringB.map(radius)) > Math.max(...ringA.map(radius)),
      "couronne extérieure trop proche"
    );
  });
}

test("à effectif égal, la couronne concernée emprunte la fenêtre suivante", () => {
  // Le cas de BF211, mesuré sur les angles plutôt que sur l'apparence : trois
  // dedans sur [104°, 168°] au pas de 32°, trois dehors sur [98°, 174°] au pas
  // de 25,33° — et non un demi-pas ajouté aux bornes, qui posait le dernier
  // disque à 184°, sous l'horizontale du logo.
  const rings = [inner(3), outer(3)];
  const [dedans, dehors] = byRing(rings, places(rings, DESKTOP));

  assertAngles(dedans, [104, 136, 168]);
  assertAngles(dehors, [98, 123.33, 148.67]);
});

test("les fenêtres angulaires suivent l'effectif de leur propre couronne", () => {
  // La version antérieure imposait à l'extérieure la fenêtre de l'intérieure,
  // ce qui resserrait ses angles sur un rayon calculé pour le pas large.
  const rings = [inner(4), outer(3)];
  const [dedans, dehors] = byRing(rings, places(rings, DESKTOP));

  assertAngles(dedans, [98, 123.33, 148.67, 174]);
  assertAngles(dehors, [104, 136, 168]);
});

test("une couronne vide laisse l'autre prendre sa place", () => {
  // Décocher « Afficher les boutons » vide la couronne intérieure. Les vides
  // sont écartées AVANT l'attribution des rayons : les raccourcis remontent
  // donc au rayon intérieur, sans cas particulier.
  const seule = places([inner(0), outer(3)], DESKTOP);
  const accompagnee = byRing([inner(4), outer(3)], places([inner(4), outer(3)], DESKTOP))[1];

  assert.equal(seule.length, 3);
  assert.ok(
    Math.max(...seule.map(radius)) < Math.min(...accompagnee.map(radius)),
    "les raccourcis restent loin alors que la place est libre"
  );
});

test("un seul bouton se pose au milieu de l'arc", () => {
  const spots = places([inner(1)], DESKTOP);
  assert.equal(spots.length, 1);
  assertAngles(spots, [135]);
  // Pas d'écart à respecter : `ringRadius` rend son rayon plancher de 92 px.
  assert.ok(Math.abs(radius(spots[0]) - 92) < 1, radius(spots[0]));
});

test("sans aucun bouton, il n'y a rien à placer", () => {
  assert.deepEqual(places([], DESKTOP), []);
  assert.deepEqual(places([inner(0), outer(0)], DESKTOP), []);
  assert.deepEqual(places(null, DESKTOP), []);
});

test("sur un téléphone, la constellation tient encore en arc", () => {
  // La figure s'étend à ~214 px du centre du logo, lui-même à 48 px du coin :
  // il lui faut ~280 px par axe. Un écran de téléphone les a.
  const spots = places([inner(4), outer(3)], { width: 375, height: 667 });
  assert.ok(new Set(spots.map((p) => p.x)).size > 1, "les boutons doivent rester déployés");
});

test("dans une fenêtre vraiment exiguë, elle devient une colonne", () => {
  const rings = [inner(4), outer(3)];
  const spots = places(rings, { width: 280, height: 520 });

  assert.equal(spots.length, 7);
  assert.deepEqual(
    spots.map((p) => p.x),
    [0, 0, 0, 0, 0, 0, 0],
    "la colonne s'aligne sur le logo"
  );
  assert.deepEqual(
    spots.map((p) => p.y),
    [-56, -112, -168, -224, -280, -336, -392],
    "un pas régulier, et aucun doublon"
  );
});

test("une fenêtre sans dimension connue passe en colonne plutôt qu'en arc", () => {
  // `window.innerWidth` vaut 0 dans certains cadres : l'arc y déborderait.
  const spots = places([inner(2), outer(3)], {});
  assert.deepEqual(spots.map((p) => p.x), [0, 0, 0, 0, 0]);
});

test("la couronne intérieure éclot la première, l'extérieure suit", () => {
  const rings = [inner(4), outer(3)];
  const [dedans, dehors] = byRing(rings, places(rings, DESKTOP));

  // Le plus proche du logo part en premier, les suivants en cascade.
  assert.deepEqual(dedans.map((p) => p.delay), ["0.09s", "0.06s", "0.03s", "0.00s"]);
  assert.deepEqual(dehors.map((p) => p.delay), ["0.12s", "0.15s", "0.18s"]);
});

test("ringRadius donne le rayon minimal qui tient l'écart demandé", () => {
  assert.equal(geo.ringRadius(0, geo.FAB_DIAMETER), 92, "pas d'écart : rayon plancher");

  for (const step of [12, 20, 25.33, 32, 64]) {
    for (const diameter of [geo.FAB_DIAMETER, geo.FAB_DIAMETER_OUTER]) {
      const r = geo.ringRadius(step, diameter);
      // La corde entre deux disques voisins doit valoir au moins leur diamètre
      // plus le jeu. L'arrondi au pixel autorise un demi-pixel de moins.
      const chord = 2 * r * Math.sin(((step * Math.PI) / 180) / 2);
      assert.ok(
        chord >= diameter + geo.FAB_GAP - 0.5,
        `pas de ${step}° sur ${diameter}px : corde de ${chord.toFixed(1)} px`
      );
    }
  }

  // Et il reste minimal : un pas plus serré demande un rayon plus grand.
  assert.ok(geo.ringRadius(12, geo.FAB_DIAMETER) > geo.ringRadius(32, geo.FAB_DIAMETER));
});
