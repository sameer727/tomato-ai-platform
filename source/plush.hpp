#pragma once
#include "stage.hpp"
const Mat red(0xe81e10), shadeRed(0xc5100c), threadRed(0xe52b20), wine(0x9a0a09);
const Mat cream(0xffe3bd),floss(0xf1d5b4),jet(0x101013),leaf(0x617d46),moss(0x617f54),darkMoss(0x36553e),stem(0x839865),deep(0x1c2127),whitehot(0xffedca),blue(0x3173a4),yellow(0xf4b726),gold(0xe89418);
float surface(float x,float y){return 1.15f*sqrtf(max(.001f,1-sq(x/1.24f)-sq(y/1.139f)));}
void body(T B){
 grid(132,72,B,red,[&](float u,float v){
   float a=TAU*u,b=PI*(v-.5f),h=sin(b),q=max(.0f,cosf(b));
   float grain=.0021f*sinf(18*a+.03f)*sinf(28*b+1.5f)+.003f*cosf(12*a+5*b)+.0011f*cos(31*a+12*b);
   float seam=.007f*expf(-600.f*sq(cos(a+.25f)));
   float r=q*(1+grain+.0027f*sin(a*5+.1f)*q-seam);
   return V{1.24f*r*sin(a),1.139f*h+.012f*powf(max(0.f,-h),13),1.15f*r*cos(a)};
 });
}
void crown(T B,float waveT){
 T G=B*ry(.19f)*move({.036f,.955f,.47f})*rz(-.086f+.038f*sin(waveT))*rx(.154f+.056f*sin(waveT));
 // A curved, hand-cut envelope with a rounded, four-point silhouette.
 V corners[]={
   {-.085f,-.038f,.614f},{-.34f,-.01f,.547f},{-.65f,.197f,.455f},{-.775f,.335f,.383f},
   {-.746f,.289f,.287f},{-.478f,.053f,.015f},{-.476f,.173f,-.295f},{-.422f,.295f,-.566f},
   {-.262f,.144f,-.556f},{.046f,.021f,-.39f},{.376f,.181f,-.535f},{.59f,.237f,-.551f},
   {.586f,.135f,-.397f},{.494f,.036f,.004f},{.715f,.232f,.323f},{.762f,.219f,.402f},
   {.645f,.067f,.524f},{.396f,-.024f,.629f},{.179f,-.035f,.63f},{.037f,-.016f,.561f}};
 grid(180,36,G,Mat(0x516e45),[&](float u,float v){
   u*=20;
   int i=int(u);
   float f=u-i;
   auto p=[&](int j){return corners[(i+j+20)%20];};
   V A=p(-1),B0=p(0),C=p(1),D=p(2);
   V edge=B0+(C-A)*(.5f*f)+(A*2-B0*5+C*4-D)*(.5f*f*f)+(B0*3-A-C*3+D)*(.5f*f*f*f);
   float a=(v-.5f)*PI, r=spow(max(0.f,cos(a)),.69f);
   float h=spow(sin(a),.9f)*(.164f-.102f*edge.y)+r*r*edge.y+.03f*r*r*sinf(waveT+u*(TAU/20.f));
   return V{r*edge.x,h,r*edge.z};
 });
 // Soft-sided stem with a rolled cap and a running stitch.
 layer=3; T S=G*move({0,.30f,0})*rz(-.009f+.036f*sin(waveT));
 grid(72,38,S,stem,[&](float u,float v){
   float a=TAU*u,b=PI*(v-.5f),rr=.222f*spow(max(0.f,cosf(b)),.284f);
   return V{rr*(1+.024f*sin(b))*sin(a),.267f*spow(sin(b),.30f),rr*cos(a)};
 });
 for(int j=0;j<23;j++){
   float a=j*TAU/23;
   auto q=[](float a){return V{.197f*sin(a),.247f,.197f*cos(a)};};
   tube(S,q(a),q(a+.079f)+V{0,.008f,0},q(a+.156f),.0075f,Mat(0x92a775),.006f,6,2,false);
 }
}
V border(float a,float u,float v){
 return V{u*spow(cosf(a),.86f),v*spow(sinf(a),.97f),0};
}
void face(T B,float blinking,float dart,float eyeUp,float talk=0){
 for(int side:{-1,1}){
   const float R=side<0?.342f:.346f;
   float sy=max(.041f,1-blinking);
   V origin={side*.339f,.034f+(side<0?-.006f:.003f),0};
   auto Eye=[&](bool black,float u){
     if(!black)return border(u*TAU,R,.533f);
     V d={.023f+dart*.03f,-.002f+.029f*eyeUp,0};
     float cut=.535f;
     if(u<.74f)return d+border((2*u/.74f-1)*(PI-cut),.259f,.438f);
     V top=d+border(PI-cut,.259f,.438f), low=d+border(PI+cut,.259f,.438f);
     V notch=d+V{.001f,.004f,0};
     return u<.87f?mix(top,notch,(u-.74f)/.13f):mix(notch,low,(u-.87f)/.13f);
   };
   auto sculpt=[&](V point,float dep){
     float x=origin.x+point.x-.094f*point.y*sy,y=origin.y+point.y*sy-.018f;
     return V{x,y,surface(x,y)+dep};
   };
   for(int black:{0,1}){
     layer=black?5:4;Mat m=black?jet:cream;
     grid(100,20,B,m,[&](float u,float v){
      float d=(v-.50f)*PI;
      V edge=Eye(black,u);
      V from=black?V{.108f,.001f,0}:V{};
      V loc=mix(from,edge,spow(max(.0f,cos(d)),.48f));
      float depth=black?.060f+.021f*spow(sin(d),.68f):.008f+.039f*spow(sin(d),.52f);
      return sculpt(loc,depth);
     });
   }
   if(sy>.24f) for(int k=0;k<48;k++){
     float a=k/48.f;
     auto sew=[&](float u,float t){return sculpt(Eye(false,u)*.944f,t);};
     tube(B,sew(a,.031f),sew(a+.005f,.054f),sew(a+.011f,.031f),.0075f,floss,.007f,6,2,false);
   }
 }
 const float y=-.65f+.06f*talk;
 auto chin=[&](float x){return V{x,y,surface(x,y)+.014f};};
 tube(B,chin(-.111f),chin(.0f)+V{0,-.009f,.009f},chin(.11f),.022f,jet,.022f,14,8,true);
 if(talk>.02f)ell(B,chin(.0f)-V{0,talk*.036f,0},{.101f,.061f*talk,.026f},jet,.84f,26);
}
void leg(float side,V root,V toe,float roll,float turn,float lift){
 V ankle=toe+V{-.03f*side,.037f,-.083f};
 V knee=mix(root,ankle,.5f)+V{-.017f*side,-.027f+.23f*lift,.065f};
 tube({},root,knee,ankle,.182f,shadeRed,.193f,36,26);
 T S=move(toe)*ry(turn)*rz(roll)*rx(-.04f-lift*.34f);
 ell(S,{0,0,-.014f},{.239f,.273f,.224f},shadeRed,.866f,54);
 T F=S*move({0,.0f,.155f});
 ell(F,{0,0,.002f},{.212f,.202f,.057f},Mat(0xce150e),.886f,38);
 for(int k=0;k<25;k++){
  float a=TAU*k/25.f;
  auto q=[](float a,float z){return V{.208f*cos(a),.197f*sin(a),z};};
  tube(F,q(a,-.007f),q(a+.061f,.049f),q(a+.136f,-.003f),.010f,threadRed,.01f,6,3,false);
 }
 feet.push_back({toe.x,toe.y-.222f-lift,toe.z,lift});
}
void arm(V root,V elbow,V paw,float radius=.164f){
 tube({},root,elbow,paw,radius*.94f,shadeRed,radius,28,28);
 ell({},paw,{radius*1.173f,radius*1.134f,radius*1.132f},Mat(0xd5130f),.963f,38);
}
