#pragma once
#include "stage.hpp"
const Mat berry(0xff3220,.29,.144,14),skin(0xf12a19,.24,.105,16),cream(0xfff6df,.155,.12,20),gold(0xffb508,.38,.4,18),yellow(0xffd02d,.29,.36,15),leaf(0x83d029,.295,.08,20),midgreen(0x479c21,.24,.11,18),leafline(0x88c62a,.245,.12,16),gum(0xe7c690,.09,.055,18),blue(0x3069d9,.26,.24,26),deep(0x242031,.1,.13,21),whitehot(0xffffff,.35,.3,16),mouth(0x4e0d19,.04,.03,20),pupil(0x291312,.065,.39,39);
float radius(float a,float h){return sqrt(max(0.f,1-h*h))*(1+.075f*cos(a*8)*(.5f+.5f*h*h)+.062f*h);}
float front(float x,float y){float a=0;for(int j=0;j<5;j++)a=asin(clamp(x/(1.205f*radius(a,y)),-.985f,.985f));return .99f*radius(a,y)*cos(a);}
void tomato(T B,float tw){
 grid(144,60,B,berry,[=](float u,float v){
   float a=u*TAU,h=sin((v-.5f)*PI),r=radius(a,h);
   return V{1.205f*r*sin(a),h-.13f*powf(max(0.f,h),10)+.08f*powf(max(0.f,-h),10),.99f*r*cos(a)};
 });
 ell(B,{0,.878f,0},{.26f,.115f,.26f},midgreen);
 // A ring of individually curled, folded leaves.
 for(int j=0;j<7;j++){
  float az=j*(TAU/7)+.24f;T L=B*ry(az);
  float span=.77f+.075f*sin(j*8.f),spring=.087f*sin(tw+.6f*j);
  float len=.222f+.075f*cos(j*1.8f),fold=.271f+.095f*sin(j*28.f);
  auto path=[=](float v){float k=v*v;return V{.105f*sinf(v*PI),.873f+len*sin(PI*v)-fold*k+spring*k+.155f*powf(v,9),.013f+span*v};};
  grid(24,30,L,(j%3==0?midgreen:leaf),[=](float u,float v){
   const float w=powf(max(0.f,sin(PI*v)),.73f);
   V p=path(v);float a=TAU*u;
   return p+V{.24f*w*cos(a),.076f*w*sin(a)+.063f*w*abs(cos(a)),0};
  });
  ribbonTube(L,[=](float u){float v=.10f+u*.82f;auto p=path(v);return p+Y*(.075f*powf(max(0.f,sin(PI*v)),.73f));},.015f,.003f,leafline,8,18,false);
 }
 tube(B,{0,.96,0},{-.02f+.05f*cos(tw),1.32f,0},{.13f+.095f*sin(tw),1.416f,.02f},.091f,midgreen,.053f);
}
void expression(T B,float glance,float look,float blink,float opening,float smile,float brows=0){
 // Independent white eyeballs, brown irises, pupils, two reflected lights.
 for(int i:{-1,1}){
  float s=i;V pivot={.302f*s,.229f,.987f};
  T E=B*move(pivot)*rz(.092f*s)*ry(s*.075f);
  float sy=max(.015f,1-blink);
  if(sy>.10f){
   E.y=E.y*sy;
   ell(E,{0,0,0},{.302,.365,.23},cream,1,48);
   T P=E*move({.094f*glance-.028f*s,.104f*look-.016f,.204f})*ry(.35f*glance-s*.05f)*rx(-.30f*look);
   ell(P,{0,0,0},{.148,.185,.051},Mat(0x623018,.09,.16,30),1,32);
   ell(P,{0,.014f,.014f},{.135,.165,.054},pupil,1,32);
   ell(P,{-.042f,.089f,.065f},{.043,.05,.017},whitehot,1,18);
   ball(P,{.058f,-.045f,.066f},.016f,whitehot);
  }else{
    tube(E,{-.188f,0,.056f},{0,.09f,.095f},{.188f,0,.056f},.031f,pupil);
  }
  float x=.373f*s,y=.65f+brows*.06f;
  tube(B,{x-.117f*s,y,front(x-.117f*s,y)+.016f},{x,y+.071f,front(x,y)+.015f},{x+.105f*s,y-.014f,front(x+.105f*s,y-.014f)+.012f},.024f,Mat(0x8a1c15,.08,.01),.017f);
  for(V p:vector<V>{{.684f,-.032f,.036f},{.755f,.007f,.025f},{.735f,-.099f,.029f},{.648f,-.113f,.021f}})
    ball(B,{p.x*s,p.y,front(p.x*s,p.y)-.004f},p.z,Mat(0xb01e16,.05,0),14);
 }
 float width=.272f+.07f*smile;
 auto top=[=](float x){return -.187f+.067f*x*x*smile;};
 auto bot=[=](float x){return top(x)-(.042f+.26f*opening)*sqrt(max(0.f,1-x*x))*(1-.53f*x*x);};
 auto pos=[=](float x,float y,float extra){return V{x,y,front(x,y)+extra};};
 grid(48,9,B,mouth,[=](float u,float v){float k=2*u-1;return pos(k*width,mix(top(k),bot(k),v),.016f);},false);
 if(opening>.15){
   grid(32,6,B,Mat(0xff615e,.08,.13),[=](float u,float v){
    float k=(u-.5f)*2,p=k*.663f;float h=bot(p)+.008f;
    return pos(p*width,h+v*opening*.107f*(1-k*k),.024f);
   },false);
   float toothY=top(-.2)-.037f;
   ell(B,{-.072f,toothY,front(-.072f,toothY)+.021f},{.068f,.057f*min(1.f,opening*1.35f),.028f},cream,.57f);
 }
 for(int s:{-1,1})ball(B,pos(width*s,top(1)-.011f,.012f),.021f,mouth);
}
void sneaker(T S){
 // Heel, outsole, thick welt and an independently rotated toe box.
 ell(S,{0,-.126f,.057f},{.312f,.10f,.474f},gum,.61f,36);
 ell(S,{0,-.088f,.058f},{.319f,.104f,.483f},cream,.61f,42);
 ell(S,{0,.005f,.05f},{.295f,.165f,.444f},Mat(0xffe6bb,.11,.08,21),.74f,38);
 ell(S,{0,.114f,-.085f},{.269f,.161f,.274f},cream,.72f,34);
 ell(S,{0,.049f,.308f},{.284f,.106f,.189f},cream,.67f,34);
 for(float s:{-1.f,1.f}){
    T L=S*move({.279f*s,.047f,.075f});
    tube(L,{-.045f*s,.02f,-.245f},{.046f*s,.145f,-.029f},{0,.013f,.047f},.037f,blue);
    tube(L,{0,.013f,.047f},{-.006f*s,-.034f,.116f},{-.042f*s,.031f,.194f},.037f,blue);
    ell(S,{.246f*s,.136f,-.182f},{.031,.055,.115},berry,.7f,18);
 }
 for(int i=0;i<3;i++){
  float h=.217f-.031f*i,z=.108f+i*.062f;
  tube(S,{-.146f,h-.021f,z},{0,h+.049f,z+.017f},{.146f,h-.021f,z},.0185f,cream);
 }
 for(int i=0;i<6;i++)ell(S,{0,-.222f,-.225f+.105f*i},{.20f,.007f,.026f},Mat(0xd9b680),.65f,12);
 ell(S,{0,.235f,-.066f},{.202,.046,.204},berry,.62f,20);
}
void glove(T hand,float side,bool spread,float curl=0){
 T U=hand; U.x=U.x*side;
 ell(U,{0,0,0},{.199f,.203f,.144f},cream,.91f,24);
 ell(U,{0,-.139f,-.014f},{.161f,.071f,.142f},Mat(0xffe8c0,.15,.1),.72f,22);
 for(int j=-1;j<=1;j++){
    float w=j;float f=spread?1.f:.46f;
    V start={w*.109f,.097f,.017f},end={w*(.10f+f*.085f),.14f+f*(.172f-.048f*abs(w)),.034f+curl*.08f};
    tube(U,start,{w*.15f,.205f,.012f},end,.080f,cream,.064f,14,6);
 }
 tube(U,{-.109f,-.033f,.075f},{-.217f,-.021f,.117f},{-.236f,.081f+.02f*curl,.137f},.084f,cream,.074f,16,7);
}
void gem(T G){
 roundbox(G,{},{.244f,.244f,.244f},.073f,gold,36);
 for(int i=0;i<4;i++){
    T R=G*ry(PI*i*.5f)*move({0,0,.249f});
    V a={-.116f,.016f,0},b={.058f,.114f,0},c={.077f,-.086f,0};
    rod(R,a,b,.016f,cream);rod(R,a,c,.016f,cream);
    for(auto p:{a,b,c})ball(R,p,.041f,cream);
 }
}
void headset(T Tm,float talk){
 ribbonTube(Tm,[](float v){float a=(v-.5f)*PI;return V{sin(a)*1.26f,cos(a)*1.09f+.053f,-.09f};},.064f,.064f,deep,14,36);
 for(float s:{-1.f,1.f}){
  ell(Tm,{1.23f*s,.05,.01},{.166,.357,.326},deep,.68f);
  ell(Tm,{1.354f*s,.05,.016},{.116,.308,.26},blue,.73f);
  ell(Tm,{1.447f*s,.05,.016},{.037,.163,.149},cream,.84f);
 }
 tube(Tm,{1.27f,0,.26},{1.31f,-.49f,.84f},{.58f,-.345f+.025f*talk,1.f},.035f,deep);
 ell(Tm,{.53f,-.345f+.025f*talk,1.f},{.166,.086,.082},deep,.72);
}
