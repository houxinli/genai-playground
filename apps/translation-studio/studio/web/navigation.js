// Keep private search strings and reading positions in tab memory, outside history.state.
export function parentRoute(hash) {
  const [section,id,sub] = hash.replace(/^#\/?/,"").split("/");
  if (section==="review")return "study/patterns";
  if (section==="read") return /^[a-f0-9]{64}$/.test(id) ? "books" : "library";
  if (section==="books" || (section==="offline" && !id)) return "";
  if (section==="study" && id==="patterns")return sub?"study/patterns":"books";
  if (section==="library" && sub==="versions" && /^[a-f0-9]{64}$/.test(id)) return "library/"+id;
  if (id && ["library","study","jobs","offline","imports"].includes(section)) return section;
  return section && section!=="overview" ? "overview" : "";
}

export function createNavigation(history,location,scrollY) {
  const entries=new Map();
  const session=Date.now().toString(36);
  let serial=0;
  function make(previous,view={},push=false) {
    const id=session+"-"+(++serial);
    const next={id,previous,view,hash:location.hash,scroll:0};
    if(push) history.pushState({studio:id},"",location.href);
    else history.replaceState({studio:id},"",location.href);
    entries.set(id,next);
    if(entries.size>100) entries.delete(entries.keys().next().value);
    return next;
  }
  let current=make(null), replacing=false;

  function arrive() {
    const dest=entries.get(history.state?.studio);
    if (dest===current && current.hash===location.hash) return false;
    current.scroll=scrollY();
    current=dest && dest.hash===location.hash ? dest : make(replacing?null:current.id);
    replacing=false;
    return true;
  }

  function checkpoint() {
    const view=current.view;
    current.scroll=scrollY();
    current.view=JSON.parse(JSON.stringify(view));
    current=make(current.id,view,true);
  }

  function back() {
    if (entries.has(current.previous)) {
      history.back();
      return;
    }
    const target=parentRoute(location.hash);
    if (target) {replacing=true;location.replace("#/"+target);}
  }
  return {arrive,checkpoint,back,
    clean(hash){
      history.replaceState({studio:current.id},"",hash);
      current.hash=hash;
    },
    canBack:()=>entries.has(current.previous) || !!parentRoute(location.hash),
    get view(){return current.view;},
    get scroll(){return current.scroll;},
  };
}
