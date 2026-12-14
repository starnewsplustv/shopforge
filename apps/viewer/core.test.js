const SF = require("./src/core.js");
const fx = require("./src/fixtures.json");
const pan = SF.fromDefinition(fx.pan, fx.recipe), plate = SF.fromDefinition(fx.plate, null);
const sp = SF.stats(pan), sl = SF.stats(plate);
console.log("pan blank", sp.blank.size, sp.blank.area, "outline", sp.blank.outline.length, "bd", sp.bp.bd, "vol", sp.vol, "checks", SF.check(pan));
console.log("plate", sl.size, sl.vol, sl.massKg, SF.check(plate), sl.blank.outline);
// expected from expected_blank.md
console.assert(Math.abs(sp.blank.size[0]-493.0477868)<1e-6 && Math.abs(sp.blank.size[1]-343.0477868)<1e-6, "blank size");
console.assert(Math.abs(sp.blank.area-158928.297)<0.01, "blank area "+sp.blank.area);
console.assert(Math.abs(sp.bp.bd-3.4761066)<1e-6, "bd");
console.assert(Math.abs(sl.vol-(300*140*3-4*Math.PI*25*3))<1e-6,"plate vol");
// edits
const p2 = JSON.parse(JSON.stringify({...pan, src:null})); p2.holes[0].x = 5; console.log(SF.check(p2).map(c=>c.code+(c.fatal?"!":"")));
p2.holes[0].x=40; p2.flanges["+x"].h=4.5; console.log(SF.check(p2).map(c=>c.code+(c.fatal?"!":"")));
p2.flanges["+x"].on=false; console.log(SF.stats(p2).blank.outline.length, SF.check(p2).length);
console.log(SF.parseLen("5-1/2","in"), SF.parseLen("3/8","in"), SF.parseLen("12.5","mm"), SF.parseLen("x","mm"));
const d = SF.toDefinition(pan); console.log(JSON.stringify(d).length, d.features.length, d.constraints.length, d.bend_recipe);
