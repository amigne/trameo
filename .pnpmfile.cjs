// TypeScript 7 n'expose plus l'API JavaScript du compilateur (ts.factory…).
// Les outils qui en dépendent reçoivent TypeScript 5 en dépendance directe ;
// le projet lui-même est vérifié avec TypeScript 7.
const NEEDS_TS5 = new Set(["openapi-typescript"]);

module.exports = {
  hooks: {
    readPackage(pkg) {
      if (NEEDS_TS5.has(pkg.name)) {
        if (pkg.peerDependencies) delete pkg.peerDependencies.typescript;
        pkg.dependencies = { ...pkg.dependencies, typescript: "5.9.3" };
      }
      return pkg;
    },
  },
};
