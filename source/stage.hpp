#pragma once
#include <cmath>
#include <cstdio>
#include <algorithm>
#include <vector>
#include <string>
#include <cstdint>
using namespace std;
constexpr float PI=3.141592653589793f, TAU=PI*2;
float sat(float a){return min(1.f,max(0.f,a));}
float ease(float a){a=sat(a);return a*a*(3-2*a);}
float wave(float a){return .5f+.5f*sin(a);}
float spow(float a,float p){return copysign(pow(abs(a),p),a);}
struct V{
 float x=0,y=0,z=0;
 V operator+(V b)const{return{x+b.x,y+b.y,z+b.z};}
 V operator-(V b)const{return{x-b.x,y-b.y,z-b.z};}
 V operator*(float s)const{return{x*s,y*s,z*s};}
 V operator*(V s)const{return{x*s.x,y*s.y,z*s.z};}
 V operator/(float s)const{return *this*(1.f/s);}
 float dot(V b)const{return x*b.x+y*b.y+z*b.z;}
 V cross(V b)const{return{y*b.z-z*b.y,z*b.x-x*b.z,x*b.y-y*b.x};}
 float len()const{return sqrt(dot(*this));}
 V unit()const{return *this/max(.000001f,len());}
};
V rgb(int hex){return V{float((hex>>16)&255),float((hex>>8)&255),float(hex&255)}/255;}
const V X={1,0,0},Y={0,1,0},Z={0,0,1},white={1,1,1};
struct T{
 V x=X,y=Y,z=Z,p={};
 V rot(V q)const{return x*q.x+y*q.y+z*q.z;}
 V operator()(V q)const{return p+rot(q);}
 T operator*(const T& a)const{return {rot(a.x),rot(a.y),rot(a.z),(*this)(a.p)};}
};
T move(V v){return {X,Y,Z,v};}
T rx(float a){return {X,Y*cos(a)+Z*sin(a),Z*cos(a)-Y*sin(a),{}};}
T ry(float a){return {X*cos(a)-Z*sin(a),Y,Z*cos(a)+X*sin(a),{}};}
T rz(float a){return {X*cos(a)+Y*sin(a),Y*cos(a)-X*sin(a),Z,{}};}
float mix(float a,float b,float t){return a+(b-a)*t;}
V mix(V a,V b,float t){return a+(b-a)*t;}
#include "fleece.hpp"
struct Mat {V c;float sheen,gloss,shine; Mat(int color=0xfff3db,float s=.1,float g=.09,float sh=22):c(rgb(color)),sheen(s),gloss(g),shine(sh){}};
struct Vert{V p,n,uv;};
int layer=0;
struct Tri{Vert a,b,c;Mat m;int layerID=layer;};
vector<uint8_t> groupID;
int W,H;
float scaleP,centerY,lightF=1;
vector<Tri> tris;
vector<float> depth,occ,edge;
vector<V> colors;
T camera={};
float groundLift=0,shadowX=0,shadowY=.518f,shadowS=1;
V screen(V v){auto q=camera(v);return {W*.5f+q.x*scaleP,H*.5f-(q.y-centerY)*scaleP,q.z};}
template<typename F> void grid(int nx,int ny,T t,Mat m,F shape,bool wrap=true){
 vector<Vert> a((nx+1)*(ny+1));
 auto A=[&](int i,int j)->Vert&{return a[i+j*(nx+1)];};
 for(int j=0;j<=ny;j++)for(int i=0;i<=nx;i++){V v=shape(float(i)/nx,float(j)/ny); auto &l=A(i,j);l.p=t(v);l.uv={v.x+.131f*v.z+.49f*v.y,v.y-.27f*v.x-.24f*v.z,v.z};}
 for(int j=0;j<=ny;j++)for(int i=0;i<=nx;i++){
   int x0=i?i-1:(wrap?nx-1:0),x1=i<nx?i+1:(wrap?1:nx);
   int a1=min(j+1,ny),a0=max(j-1,0);
   V x=A(x1,j).p-A(x0,j).p;
   if(x.dot(x)<1e-11f){int h=j==ny?ny-1:1;x=A(x1,h).p-A(x0,h).p;}
   V y=A(i,a1).p-A(i,a0).p;
   A(i,j).n=camera.rot(x.cross(y).unit());
 }
 for(auto&v:a)v.p=screen(v.p);
 for(int j=0;j<ny;j++)for(int i=0;i<nx;i++){
  auto l=A(i,j),r=A(i+1,j),d=A(i,j+1),u=A(i+1,j+1);
  tris.push_back({l,r,d,m});tris.push_back({r,d,u,m});
 }
}
void ell(T t,V p,V r,Mat m,float power=1.f,int n=30){
 grid(n,n/2,t*move(p),m,[=](float u,float v){
  float a=TAU*u,b=PI*(v-.5f),c=max(0.f,cos(b));
  V w={sin(a)*c,sin(b),cos(a)*c};
  if(power!=1){w={spow(w.x,power),spow(w.y,power),spow(w.z,power)};}
  return w*r;
 });
}
void roundbox(T t,V p,V r,float bevel,Mat m,int n=28){
 grid(n,n/2,t*move(p),m,[=](float u,float v){
   float a=TAU*u,b=PI*(v-.5f),c=max(0.f,cos(b));V w={sin(a)*c,sin(b),cos(a)*c};
   auto comp=[&](float x,float y){return clamp(x*100.f,-1.f,1.f)*(y-bevel)+x*bevel;};
   return V{comp(w.x,r.x),comp(w.y,r.y),comp(w.z,r.z)};
 });
}
void ball(T t,V p,float r,Mat m,int n=18){ell(t,p,{r,r,r},m,1,n);}
template<typename F> void ribbonTube(T t,F path,float r0,float r1,Mat m,int n=12,int len=14,bool caps=true){
 V q=path(1)-path(0);V ref=abs(q.unit().z)<.86?Z:Y;
 grid(n,len,t,m,[=](float u,float v){
   V tang=(path(v+.001f)-path(v-.001f)).unit(),a=ref.cross(tang).unit(),b=tang.cross(a);
   return path(v)+(a*cos(TAU*u)+b*sin(TAU*u))*mix(r0,r1,v);
 });
 if(caps){ball(t,path(0),r0,m,n);ball(t,path(1),r1,m,n);}
}
void tube(T t,V a,V mid,V b,float r,Mat m,float r2=0,int n=14,int len=12,bool caps=true){
 ribbonTube(t,[=](float v){return a*((1-v)*(1-v))+mid*(2*v*(1-v))+b*(v*v);},r,r2==0?r:r2,m,n,len,caps);
}
void rod(T t,V a,V b,float r,Mat m){tube(t,a,(a+b)*.5,b,r,m,r,12,2);}
void raster(const Tri& tr){
 V p=tr.a.p,q=tr.b.p,r=tr.c.p;
 int xl=max(0,int(ceil(min({p.x,q.x,r.x})))),xh=min(W-1,int(floor(max({p.x,q.x,r.x}))));
 int yl=max(0,int(ceil(min({p.y,q.y,r.y})))),yh=min(H-1,int(floor(max({p.y,q.y,r.y}))));
 if(xh<xl||yh<yl)return;
 V b=q-p,c=r-p;
 float det=b.x*c.y-b.y*c.x;if(abs(det)<1e-7f)return;
 float u1=c.y/det,u2=-c.x/det,v1=-b.y/det,v2=b.x/det;
 V key={-.565,.665,.489},halfv=(key+Z).unit(),rim={.76,.60,-.23},m=tr.m.c;
 for(int y=yl;y<=yh;y++){
  for(int x=xl;x<=xh;x++){
   float u=u1*(x-p.x)+u2*(y-p.y),v=v1*(x-p.x)+v2*(y-p.y);
   if(u<-.00001||v<-.00001||u+v>1.00001)continue;
   int i=y*W+x;
   float z=p.z+u*b.z+v*c.z;
   if(z<depth[i])continue;
   depth[i]=z;groupID[i]=tr.layerID;
   V N=(tr.a.n*(1-u-v)+tr.b.n*u+tr.c.n*v).unit();if(N.z<0)N=N*(-1);
   float ua=(tr.a.uv.x+(tr.b.uv.x-tr.a.uv.x)*u+(tr.c.uv.x-tr.a.uv.x)*v);
   float va=(tr.a.uv.y+(tr.b.uv.y-tr.a.uv.y)*u+(tr.c.uv.y-tr.a.uv.y)*v);
   float za=tr.a.uv.z+u*(tr.b.uv.z-tr.a.uv.z)+v*(tr.c.uv.z-tr.a.uv.z);
   float thread=fibres(ua,va)*.85f+.46f*bilerp(wool,318*za-62*ua,160*ua+248*va);
   if(m.y>.55f)thread*=.74f;
   float nd=key.dot(N),f=1-N.z;
   float base=.753f+.32f*nd+.081f*N.y+.039f*sat(N.z);
   V col=m*base;
   float warmth=sat(col.x-.16f)*sat(col.x-col.z);
   float fuzz=.38f*f*f*(.58f+.32f*N.y-.24f*N.x);
   float highlight=sat((nd-.62f)*2.63f);
   col=col+V{1,.7f,.65f}*(.016f+warmth*.046f)*highlight*highlight;
   col=col+V{.80f,.78f,.71f}*(.138f*fuzz);
   if(tr.layerID==2){
     col=col*mix(V{.52f,.60f,.716f},V{1.33f,1.221f,1.242f},ease((N.y+.15f)/.93f));
   }
   float n=thread*(.865f+.212f*f);
   col=col*(1+.92f*n)+V{.189f,.174f,.149f}*(n*base)+V{.045f,.042f,.025f}*(max(n,0.f));
   colors[i]=col;

  }
 }
}
float sq(float a){return a*a;}
float gaussian(float a,float b,float sx,float sy){float v=sq(a/sx)+sq(b/sy);return v>7?0:exp(-v);}
struct Foot{float x,y,z,h;};
vector<Foot> feet;
// A soft fringe of actual curved threads. Root points are attached to mesh triangles.
void edgeFelt(){
 uint32_t seed=23;
 for(const auto& tr:tris){
   seed+=347;
   V p=tr.a.p,u=tr.b.p-p,v=tr.c.p-p;
   float area=abs(u.x*v.y-u.y*v.x)*.5f;
   if(area<.000001f)continue;
   V normal=tr.a.n;
   float side=abs(normal.z);if(side>.995f)continue;
   int count=min(90,int((.4f+1.f-side)*4160*area/(scaleP*scaleP)+uni(seed)));
   for(int k=0;k<count;k++){
    uint32_t l=seed+k*17;
    float a=uni(l+1),b=uni(l+2);if(a+b>1){a=1-a;b=1-b;}
    V q=p+u*a+v*b;
    int x0=int(q.x+.5f),y0=int(q.y+.5f);
    if(x0<1||x0>=W-1||y0<1||y0>=H-1||depth[y0*W+x0]>q.z+.008f)continue;
    V n=(normal*(1-a-b)+tr.b.n*a+tr.c.n*b).unit();
    if(n.z<0)n=n*(-1);
    const float angle=TAU*uni(l+3),amount=.006f+.029f*uni(l+4)*uni(l+4);
    const float bend=(uni(l+5)-.5f)*.017f;
    V dir=V{n.x,-n.y,.7f}*amount+V{cosf(angle),sinf(angle),0}*.026f;
    float br=.62f+.47f*uni(l+6)+.25f*n.y-.129f*n.x;
    V c=tr.m.c*br+white*(.036f+.061f*uni(l+7));
    int len=max(3,int(scaleP*(amount+.023f)));
    int last=-1;
    for(int j=0;j<=len;j++){
     float t=j/(float)len;
     int x=int(.5f+q.x+(dir.x*t+bend*3.3f*t*(1-t))*scaleP);
     int y=int(.5f+q.y+(dir.y*t+bend*2.7f*t*(1-t))*scaleP);
     if(x<0||y<0||x>=W||y>=H)continue;
     int ix=y*W+x;if(last==ix)continue;last=ix;
     if(depth[ix]>q.z+.009f)continue;
     float amp=(.41f+.37f*uni(l+8))*(1-.59f*t);
     if(depth[ix]>-50)colors[ix]=mix(colors[ix],c,amp*.75f);
     else{
       if(edge[ix]<.01f) colors[ix]=c;
       else colors[ix]=mix(colors[ix],c,.5f);
       edge[ix]+=amp*(1-edge[ix]);
     }
    }
   }
 }
}

void render(int w,int h,int SS,FILE*out){
 depth.assign(W*H,-80);edge.assign(W*H,0);colors.resize(W*H);groupID.assign(W*H,0);occ.resize(W*H);
 for(auto&tri:tris)raster(tri);
 edgeFelt();
 const int NS=24;
 int xo[NS],yo[NS];float rad[NS];
 for(int k=0;k<NS;k++){float a=2.39996f*k;float size=.016f+.23f*sq((k+.5f)/NS);rad[k]=size;xo[k]=round(size*scaleP*sin(a));yo[k]=round(size*scaleP*cos(a));}
 #pragma omp parallel for schedule(static)
 for(int y=0;y<H;y++)for(int x=0;x<W;x++){
   int i=y*W+x;float z=depth[i];if(z<-50)continue;
   float s=0;
   for(int k=0;k<NS;k++){
    int a=x+xo[k],b=y+yo[k];if(a<0||a>=W||b<0||b>=H)continue;
    float d=depth[b*W+a]-z;
    if(groupID[i]!=groupID[b*W+a]&&d>.001f) {
      float a0=sat((d-.001f)/rad[k]);
      float bias=1+.41f*(xo[k]<0)+.46f*(yo[k]<0);
      s+=bias*a0*(groupID[i]==1?1.68f:.915f)*sat(1.58f-3.3f*rad[k]);
    } else if(d>.001f&&d<.55f)s+=sat((d-.003f)/rad[k])*sat(1.24f-2.55f*d);
   }
   occ[i]=s/NS;
 }
 vector<unsigned char> pix(w*h*4);
 #pragma omp parallel for schedule(static)
 for(int py=0;py<h;py++)for(int px=0;px<w;px++){
  V col={};float alpha=0;
  for(int dx=0;dx<SS;dx++)for(int dy=0;dy<SS;dy++){
   int x=px*SS+dx,y=py*SS+dy,i=y*W+x;
   if(depth[i]<-50){
    if(edge[i]>.001f){alpha+=edge[i];col=col+colors[i]*edge[i];continue;}
    if(y<H*.575)continue;
    float a=(x-W*.5f)/scaleP,b=(H*.5f-y)/scaleP+centerY;
    float shade=.33f*gaussian(a-shadowX,b-shadowY,1.071f*shadowS,.134f*shadowS)/(1+groundLift*2.5f);
    for(auto&foot:feet){float g=foot.h;shade+=.66f*gaussian(a-foot.x,b-foot.y,.382f+g*.4f,.067f+.13f*g)*exp(-6*g);}
    float v=min(.82f,shade);alpha+=v;col=col+V{.146,.035,.025}*v;continue;
   }
   float oc=occ[i]*3,weight=3;
   if(x>2&&x<W-3&&y>2&&y<H-3){
   for(int j:{-2*W,-W-1,-W+1,-2,2,W-1,W+1,2*W})
    if(abs(depth[i]-depth[i+j])<.04){oc+=occ[i+j];weight++;}
   }
   oc/=weight;
   float a=max(.235f,1.f-.678f*oc);
   V color=colors[i]*V{a+.04f*oc,a-.05f*oc,a-.036f*oc};
   col=col+color;alpha+=1;
  }
  col=col/max(alpha,.00001f);
  int di=(py*w+px)*4;
  pix[di]=int(sat(col.x)*255+.5f);pix[di+1]=int(sat(col.y)*255+.5f);pix[di+2]=int(sat(col.z)*255+.5f);pix[di+3]=int(sat(alpha/(SS*SS))*255+.5f);
 }
 fwrite(pix.data(),1,pix.size(),out);
}
