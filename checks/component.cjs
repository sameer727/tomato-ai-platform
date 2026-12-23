// Run with React 18, react-test-renderer 18 and esbuild on the Node module path.
const { buildSync } = require('esbuild')
const { resolve } = require('node:path')
const assert = require('node:assert/strict')
const React = require('react')
const { create, act } = require('react-test-renderer')
const file=resolve(__dirname, '../apps/admin/src/components/AnimatedTomato.tsx')
const js=buildSync({ entryPoints:[file], write:false, platform:'node', bundle:true, jsx:'automatic', packages:'external' }).outputFiles[0].text
const pref=new EventTarget()
pref.matches=false
global.document=Object.assign(new EventTarget(), {hidden:false})
let saved=null
global.window={ matchMedia:()=>pref, localStorage:{getItem:()=>saved,setItem:(_,value)=>{saved=value}} }
let observer,disconnects=0
global.IntersectionObserver=class {
  constructor(fn){observer=fn}
  observe(){}
  disconnect(){disconnects++}
}
const mod={exports:{}}
new Function("module","exports","require",js)(mod,mod.exports,require)
const { AnimatedTomato, TomatoMotionToggle, Mascot, tomatoActions, tomatoAction }=mod.exports
const h=React.createElement
const draw=(action,props={})=>h('main',null,
 h(AnimatedTomato,{action,priority:true,fallback:h('i',null,'last resort'),...props}),
 h(TomatoMotionToggle))
let view
act(()=>{ view=create(draw('gateway'),{createNodeMock:()=>({})}) })
const img=()=>view.root.findByType('img').props
const btn=()=>view.root.findByType('button').props
const is=(p)=>assert.equal(img().src,'/tomato-motion/'+p+'.webp')
assert.equal(tomatoActions.length,17)
for(const key of tomatoActions){
  act(()=>view.update(draw(key)));is(key)
  assert.equal(img().alt,'')
  assert.equal(view.root.findByType('span').props['data-tomato'],key)
}
act(()=>view.update(draw('login')))
act(()=>observer([{isIntersecting:false}]))
is('login-still')
act(()=>observer([{isIntersecting:true}]))
is('login')
act(()=>btn().onClick())
assert.equal(saved,'1');is('login-still')
act(()=>view.update(draw('privacy')))
is('privacy-still')
act(()=>btn().onClick()); is('privacy')
act(()=>{document.hidden=true;document.dispatchEvent(new Event('visibilitychange'))});is('privacy-still')
act(()=>{document.hidden=false;document.dispatchEvent(new Event('visibilitychange'))});is('privacy')
act(()=>{pref.matches=true;pref.dispatchEvent(new Event('change'))});is('privacy-still')
assert.equal(view.root.findAllByType('button').length,0)
act(()=>{pref.matches=false;pref.dispatchEvent(new Event('change'))});is('privacy')
act(()=>img().onError());is('privacy-still');assert.equal(img()['data-playback'],'fallback')
act(()=>img().onError());assert.equal(view.root.findByType('i').children[0],'last resort')
act(()=>view.update(draw('playground')));is('playground')
act(()=>view.update(draw('playground',{paused:true})));is('playground-still')
act(()=>view.update(draw('thinking',{assetBase:'/console/art/'})));assert.equal(img().src,'/console/art/thinking.webp')
act(()=>view.update(h(Mascot,{name:'refund',size:120,floating:true})))
act(()=>observer([{isIntersecting:true}]))
is('refund')
assert.equal(tomatoAction('HERO'),'gateway')
assert.equal(tomatoAction('unmapped'),'idle')
assert.equal(tomatoAction('constructor'),'idle')
act(()=>view.unmount())
assert.equal(disconnects,2)
console.log('PASS / 17 actions, aliases, legacy Mascot, paths, privacy swap, pause, visibility, reduced motion, failures and observer cleanup')

const sc=buildSync({entryPoints:[resolve(__dirname,'../apps/admin/src/components/TomatoScenes.tsx')],write:false,platform:'node',bundle:true,jsx:'automatic',packages:'external'}).outputFiles[0].text
const scenes={exports:{}}
new Function('module','exports','require',sc)(scenes,scenes.exports,require)
const {LoginTomato,GatewayTomato,RefundTomato,PlaygroundTomato}=scenes.exports
function check(component, props, action) {
  act(()=>{view=create(h(component,{priority:true,...props}),{createNodeMock:()=>({})})})
  is(action)
  act(()=>view.unmount())
}
check(LoginTomato,{passwordFocused:false},'login')
check(LoginTomato,{passwordFocused:true},'privacy')
check(GatewayTomato,{},'gateway')
for(const [state,expected] of Object.entries({ready:'refund',checking:'thinking',confirming:'thinking',needs_confirmation:'idle',new_refund:'success',already_refunded:'refund',review:'idle',error:'error'}))
  check(RefundTomato,{state},expected)
for(const [state,expected] of Object.entries({empty:'playground',waiting:'thinking',streaming:'thinking',complete:'success',error:'error'}))
  check(PlaygroundTomato,{state},expected)
console.log('PASS / 16 login, dashboard, playground and refund scene mappings')
