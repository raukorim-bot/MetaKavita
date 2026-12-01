/**
 * Géométrie de la constellation de boutons. **Calcul pur.**
 *
 * Ni DOM, ni `chrome`, ni état : on lui donne l'effectif et le diamètre de
 * chaque couronne, plus la taille de la fenêtre, et il rend une position par
 * bouton. C'est ce qui le rend vérifiable composition par composition sans
 * monter la moindre page — et les deux défauts de géométrie de la 1.7.3
 * vivaient tous les deux dans une composition que les tests montés ne
 * visitaient pas.
 *
 * `content/fab-rings.js` est le seul appelant : il lit les boutons visibles,
 * appelle `places()`, et pose le résultat en variables CSS. La décision de ce
 * qui existe, elle, appartient à `composeRings()`.
 */
(function () {
  "use strict";

  if (window.__mkCompanionConstellation) return;

  // Les disques d'une même couronne ont un diamètre identique, ce qui permet
  // une formule fermée (la corde entre deux points d'un cercle) au lieu d'une
  // boucle de collision : tous les écarts sortent égaux.
  const FAB_DIAMETER = 46;
  const FAB_DIAMETER_OUTER = 38;
  const FAB_GAP = 14;
  const RING_GAP = 16;
  // Fenêtre angulaire (degrés mathématiques, sens trigonométrique depuis l'est)
  // selon le nombre d'items, réglée pour que le plus éloigné reste franchement
  // au-dessus du logo au lieu de s'aligner à côté.
  const ARC_RANGES = {
    1: [135, 135],
    2: [118, 158],
    3: [104, 168],
    4: [98, 174],
    5: [93, 178],
  };
  // En deçà, la constellation déborderait : elle s'étend jusqu'à ~214 px du
  // centre du logo, lui-même à 48 px du coin. On bascule alors en colonne.
  const MIN_VIEWPORT = 300;
  // Pas vertical du repli en colonne : le diamètre du logo, pour que la pile
  // se lise comme une suite de boutons de la même taille que lui.
  const COLUMN_STEP = 56;

  /** Rayon minimal pour que des disques espacés de `step` degrés ne se touchent pas. */
  function ringRadius(step, diameter) {
    if (!step) return 92;
    const stepRad = (step * Math.PI) / 180;
    return Math.round((diameter + FAB_GAP) / (2 * Math.sin(stepRad / 2)));
  }

  /**
   * Repli en colonne, pour une fenêtre trop exiguë : même ordre, même cadence
   * d'éclosion, une seule abscisse.
   */
  function column(rings, total) {
    const spots = [];
    let index = 0;
    for (const ring of rings) {
      for (let i = 0; i < ring.count; i += 1) {
        spots.push({
          x: 0,
          y: -(index + 1) * COLUMN_STEP,
          // Volontairement non arrondi, contrairement à l'arc : la forme de la
          // valeur est conservée telle qu'elle était avant le découpage.
          delay: `${(total - 1 - index) * 0.03}s`,
        });
        index += 1;
      }
    }
    return spots;
  }

  /**
   * Dispose les boutons en constellation : une couronne intérieure d'actions
   * (46 px) et une couronne extérieure de raccourcis (38 px).
   *
   * **Chaque couronne reçoit sa propre fenêtre angulaire, dimensionnée à son
   * propre nombre d'items.** La version antérieure imposait à l'extérieure la
   * fenêtre de l'intérieure et y resserrait ses disques d'un demi-pas pour
   * obtenir le quinconce — mais le rayon, lui, restait calculé pour le pas
   * large. En mode simplifié (2 items dedans, 3 dehors) les trois disques
   * extérieurs se posaient donc à 13,3° d'écart sur un rayon prévu pour 20° :
   * 3,2 px de chevauchement, visibles à l'œil.
   *
   * Le décalage se produit maintenant tout seul, parce que deux couronnes de
   * tailles différentes ne tombent jamais sur les mêmes angles.
   */
  function arc(rings) {
    const spots = [];
    let radius = 0;
    let previousDiameter = 0;
    let previousCount = 0;

    rings.forEach((ring, ringIndex) => {
      const count = ring.count;
      // Deux couronnes de même effectif tomberaient sur les mêmes angles. La
      // couronne concernée emprunte alors la fenêtre d'un effectif de plus et
      // s'y ancre au début : son PAS diffère de celui de l'autre, donc aucun
      // rayon n'est partagé, et elle reste entièrement dans l'arc.
      //
      // La version antérieure ajoutait un demi-pas aux bornes de la fenêtre
      // commune. Le dernier disque sortait donc de l'arc : en mode expert avec
      // l'enrichissement des tomes coupé (3 items dedans, 3 dehors), « Soutenir »
      // se posait à 184°, sous l'horizontale du logo, là où la fenêtre s'arrête
      // à 168° précisément pour que tout reste franchement au-dessus.
      const stagger = count === previousCount && count > 1;
      const slots = stagger ? count : count - 1;
      const [start, end] = ARC_RANGES[Math.min(count + (stagger ? 1 : 0), 5)] || ARC_RANGES[5];
      const span = end - start;
      const own = ringRadius(count > 1 ? span / slots : 0, ring.diameter);
      radius =
        ringIndex === 0
          ? own
          : Math.max(own, radius + previousDiameter / 2 + ring.diameter / 2 + RING_GAP);
      previousDiameter = ring.diameter;
      previousCount = count;

      for (let i = 0; i < count; i += 1) {
        const ratio = count === 1 ? 0.5 : i / slots;
        const rad = ((start + span * ratio) * Math.PI) / 180;
        // La couronne intérieure éclot la première, l'extérieure suit.
        const delay = ringIndex === 0 ? (count - 1 - i) * 0.03 : 0.12 + i * 0.03;
        spots.push({
          x: Math.round(Math.cos(rad) * radius),
          y: Math.round(-Math.sin(rad) * radius),
          delay: `${delay.toFixed(2)}s`,
        });
      }
    });
    return spots;
  }

  /**
   * Une position par bouton, couronne par couronne puis item par item — le
   * même ordre que les couronnes reçues.
   *
   * Les couronnes VIDES sont écartées avant l'attribution des rayons : c'est ce
   * qui fait que décocher « Afficher les boutons » laisse simplement la couronne
   * extérieure prendre la place de l'intérieure, sans cas particulier.
   */
  function places(rings, viewport) {
    const live = (rings || []).filter((ring) => ring && ring.count > 0);
    if (!live.length) return [];
    const width = (viewport && viewport.width) || 0;
    const height = (viewport && viewport.height) || 0;
    if (Math.min(width, height) < MIN_VIEWPORT) {
      return column(
        live,
        live.reduce((n, ring) => n + ring.count, 0)
      );
    }
    return arc(live);
  }

  window.__mkCompanionConstellation = {
    FAB_DIAMETER,
    FAB_DIAMETER_OUTER,
    FAB_GAP,
    RING_GAP,
    ARC_RANGES,
    MIN_VIEWPORT,
    COLUMN_STEP,
    ringRadius,
    places,
  };
})();
