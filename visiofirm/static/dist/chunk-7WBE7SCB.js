var listeners=new Set,openers={};function did(deed){for(let listener of listeners)listener(deed)}function onDid(listener){return listeners.add(listener),()=>{listeners.delete(listener)}}function setViews(views){openers=views}var openView=async view=>openers[view]?.();export{did,onDid,setViews,openView};
//# sourceMappingURL=chunk-7WBE7SCB.js.map
