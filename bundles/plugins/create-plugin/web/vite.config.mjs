import {fileURLToPath} from "node:url";
export default {
  define:{"process.env.NODE_ENV":JSON.stringify("production")},
  build:{
    lib:{entry:fileURLToPath(new URL("./index.mjs",import.meta.url)),formats:["es"],fileName:()=>"index.js",cssFileName:"index"},
    rollupOptions:{external:["react","react-dom","react/jsx-runtime","react/jsx-dev-runtime","@kollab/plugin"]}
  }
};
