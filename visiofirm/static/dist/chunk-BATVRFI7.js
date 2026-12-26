function placesOf(tracks){let counts=new Map;return new Map(tracks.map(({id,label})=>{let place=(counts.get(label)??0)+1;return counts.set(label,place),[id,place]}))}export{placesOf};
//# sourceMappingURL=chunk-BATVRFI7.js.map
