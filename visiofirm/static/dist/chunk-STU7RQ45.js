function latest(){let turn=0,watch=()=>{let mine=turn;return()=>mine===turn};return{begin:()=>(turn++,watch()),watch}}export{latest};
//# sourceMappingURL=chunk-STU7RQ45.js.map
