// TypeScript 7 no longer exposes the compiler's JavaScript API (ts.factory…).
// The tools that depend on it get TypeScript 5 as a direct dependency;
// the project itself is checked with TypeScript 7.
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
