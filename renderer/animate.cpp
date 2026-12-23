#include "mascot.hpp"
#include "props.hpp"
float pulse(float t,float a,float w){float d=abs(t-a);d=min(d,1.f-d);return 1-ease((d-w*.33f)/(w*.67f));}
void star(V p,float size,float turn,int tint=0xffce25){
 T S=move(p)*rz(turn);
 for(int i:{-1,1}){
   ell(S,{},V{.27f*size,1.13f*size,.24f*size},Mat(tint,.25f,.24f),1.8f,18);
   S=S*rz(PI*.5f);
 }
}
void scene(string m,float t){
 tris.clear();feet.clear();centerY=1.8125f;
 float a=t*TAU;
 bool run=m=="gateway",typing=m=="playground"||m=="thinking",wait=m=="idle"||m=="error";
 bool privacy=m=="privacy",welcome=m=="login",call=m=="refund",party=m=="success";
 float walk=a*3.f;
 float toss=sat((t-.38f)/.375f),flight=toss*(1-toss)*4;
 float hop=0;
 if(party||welcome)hop=4*max(0.f,(t-.64f)*(.905f-t))/(.265f*.265f);
 if(party)hop=max(hop,4*max(0.f,(t-.1375f)*(.4025f-t))/(.265f*.265f));
 if(run)hop=.19f*sq(sin(walk));
 float sway=(run?.060f:wait?.155f:.098f)*sin(2*a-.4f);
 float bob=.065f*sin(3*a-.25f)+.017f*sin(6*a);
 if(run)bob=-.042f*cos(2*walk);
 if(wait) bob=.05f*sin(2*a);
 float lift=hop*.393f, lean=.063f*sin(2*a)-.069f*cos(a);
 float yaw=.205f+.19f*sin(a-.65f), tilt=-.076f-.06f*cos(3*a);
 float look=.28f+.33f*cos(a),eyeY=.09f*sin(3*a),open=.85f+.108f*sin(3*a),smile=1;
 float blink=max(pulse(t,.205f,.023f),pulse(t,.835f,.022f));
 float talk=wave(11*a+sin(4*a)*1.4f);
 if(run){
   lean+=.1f*sin(walk);yaw=.24f+.122f*cos(walk)+.18f*flight;
   tilt+=-.24f*flight;look+=.43f*ease(flight*2);eyeY+=.8f*flight;
 }else if(welcome){
   yaw=.08f+.29f*sin(a+.2f);look=.5f*sin(a+.2f);lean-=.122f*cos(2*a);
 }else if(privacy){
   open=.12f;tilt=.12f+.063f*cos(2*a);yaw=.105f*sin(a);sway*=.68f;
 }else if(wait){
   look=.88f*sin(a);eyeY=.47f*cos(2*a);yaw=.27f*sin(a);lean=.146f*cos(2*a);
   open=.18f+.24f*wave(a);smile=m=="error"?-1.4f:.3f;
 }else if(typing){
   look=.72f*sin(2*a);eyeY=.51f*cos(2*a);yaw=.18f*sin(2*a);
   open=.25f+wave(4*a)*.26f;tilt-=.095f;
 }else if(call){
   yaw=-.22f+.193f*cos(a);look=-.41f+.32f*sin(2*a);open=.20f+.77f*talk;tilt+=.069f*sin(4*a);
 }else if(party){
   yaw=.22f*cos(2*a);lean=.172f*sin(2*a);look=.075f*cos(a);eyeY=.27f*hop;
 }else{
   yaw=.275f+.088f*cos(2*a);eyeY=.48f*flight;look=.52f+.26f*sin(2*a);
 }
 V center={sway,1.617f+bob+lift,0};
 shadowX=sway;groundLift=lift;shadowS=1.f+.26f*hop;
 T B=move(center)*rz(lean)*ry(yaw)*rx(tilt);
 float scale=1+.028f*sin(3*a)+.041f*hop;
 B.y=B.y*scale;B.x=B.x/sqrt(scale);
 tomato(B,(run?6:3)*a-.55f);
 expression(B,look,eyeY,blink,open,smile,hop);
 if(call)headset(B,talk);
 for(float s:{-1.f,1.f}){
    float step=run?sin(walk)*s:.21f*sin(2*a)*s;
    float airborne=max(0.f,step);
    float rise=run?.316f*airborne:.035f*airborne;
    V heel={s*.493f+s*.195f*hop+sway*.28f,.238f+rise+lift+.139f*hop,(run?.54f:.26f)*step+.02f};
    float kick=(run?-.59f:-.1f)*airborne-.35f*hop;
    T S=move(heel)*ry(s*(.35f+.065f*hop)+yaw*.65f)*rz(s*hop*.23f)*rx(kick);
    heel=S({0,.13f,-.061f});
    V hip=B({s*.445f,-.676f,-.025f});
    V knee=(hip+heel)*.5f+V{.072f*s,.005f,.157f};
    tube({},hip,knee,heel,.104f,skin,.116f,18);
    sneaker(S);
    feet.push_back({S.p.x,S.p.y,S.p.z+.113f,rise+lift});
    V P={s*(1.62f+.08f*sin(2*a+s)) +sway,1.485f+.19f*sin(3*a+s)+lift,.362f};
    V elbow={s*1.42f,1.08f+lift,.051f};
    float handR=-s*.87f, handX=.23f;
    bool stretch=true;
    if(run){
       if(s<0){
        P={-1.72f+.08f*cos(walk),1.38f+lift+.42f*cos(walk),.43f+.43f*cos(walk)};
        handR=1.76f-.65f*cos(walk);elbow={-1.45f,1.13f+.26f*cos(walk),.36f};stretch=false;
       }else{
        P={1.653f+.095f*cos(a),1.76f+.117f*sin(3*a)+.26f*sin(TAU*toss)-.056f*cos(2*walk),.56f};
        handX=.41f;handR=-1.5f;
        V cp=P+V{.075f-.155f*flight,.458f+1.06f*flight,.07f};
        T C=move(cp)*rz(.171f*sin(3*a)+TAU*toss)*ry(-.39f+.215f*cos(a)+TAU*toss)*rx(-.23f+.093f*sin(a));
        gem(C);
       }
    }else if(privacy){
       P=B({s*.309f,.199f+.034f*sin(3*a+s),1.343f});
       elbow=B({1.548f*s,-.725f,.99f});handR=-s*.22f;handX=-.13f;
    }else if(welcome||party){
       float wav=sin(5*a+s);
       if(s==-1 && !party){
         P={-1.375f+sway,1.302f+.09f*sin(2*a)+lift,.635f};elbow={-1.72f,1.065f+lift,.233f};
         handR=.52f;stretch=false;
       }else{
         P={s*(1.627f+.13f*wav-.114f*hop),2.08f+.157f*cos(5*a+s)+.209f*sin(2*a)+lift+.308f*hop,.4f};
         handR=s*(-.12f+.592f*wav);elbow={s*1.62f,1.222f+lift+.343f*hop,.195f};
       }
    }else if(call){
       if(s>0){
         P=B({1.476f,.018f,.262f});handR=-.175f;elbow=B({1.87f,-.944f,.265f});
       }else{
         P={-1.765f+.113f*cos(4*a),1.63f+.328f*sin(3*a),.505f};handR=.927f+.422f*cos(3*a);
       }
    }else if(typing){
       float swing=cos(6*a+(s>0?0.f:PI));
       P={s*(1.577f+.055f*sin(2*a)),1.67f-.121f*swing,.612f};
       handX=.73f;handR=-s*1.045f;
    }else if(wait){
       if (m=="idle" && s>0) {
         P=B({.274f,-.451f+.039f*cos(3*a),1.034f});elbow=B({1.365f,-1.126f,1});handR=.54f;stretch=false;
       }else{
         P={s*(1.588f+.162f*sin(2*a)),1.592f+.367f*cos(2*a+s*.523f),.364f};
         handX=.86f;handR=-s*1.17f;
       }
    }else{
       if(s>0){P={1.541f+.121f*cos(2*a),1.55f+.226f*sin(3*a),.4f};handX=.71f;handR=-1.32f;}
       else{P={-1.46f+.117f*cos(2*a),1.62f+.308f*cos(3*a),.434f};handR=1.f+sin(3*a)*.42f;}
    }
    if(s>0)prop(m,a,flight,P,s);
    T hand=move(P)*rz(handR)*rx(handX);
    V anchor=B({s*.994f,-.134f,.285f});
    tube({},anchor,elbow,hand({0,-.137f,0}),.101f,skin,.085f,18);
    glove(hand,s,stretch);
 }
 if(party){
    for(int k=0;k<20;k++){
      float u=fmod(t*2.f+.952f+(k%5)*.041f,1.f);
      float s=k%2?1.f:-1.f;
      float w=s*(1.03f+.99f*u+.096f*cos(k*3.45f));
      float h=1.96f+4*u*(1-u)*(1.30f+.48f*cos(k*2.81f))-1.27f*u*u;
      float rr=.045f*ease(u*7)*ease((1-u)*6);
      Mat m[]={gold,blue,Mat(0xed47bb),Mat(0x7d44f2),leaf};
      if(rr>.001f)ell(move({w,h,-.57f})*rz(k+u*9)*ry(5*u+k),{},{rr*.69f,rr*1.56f,rr*.24f},m[k%5],.48f,10);
    }
 }
 if(m=="error"||m=="idle"){
    auto G=move({-1.235f+.125f*sin(2*a),2.965f+.106f*cos(3*a),.35f})*rz(.235f*sin(2*a)-.26f);
    Mat hue=m=="idle"?blue:Mat(0xf57616);
    if(m=="idle"){
       tube(G,{-.15f,.15f,0},{-.11f,.32f,0},{.055f,.276f,0},.044f,hue);
       tube(G,{.055f,.276f,0},{.284f,.18f,0},{.043f,.028f,0},.044f,hue);
       rod(G,{.043f,.028f,0},{.018f,-.057f,0},.045f,hue);
    }else tube(G,{0,.26f,0},{.01f,.075f,0},{0,-.029f,0},.082f,hue,.051f);
    ball(G,{.01f,-.197f,0},.059f,hue);
 }
 if(!privacy&&!wait&&!party&&!typing){
  for(int k=0;k<3;k++){
    float g=wave(3*a+k*2.f);
    float xx=k==0?-1.51f:(k==1?1.023f:-1.94f);
    star({xx+.085f*sin(2*a+k), (k==1?3.192f:k==2?2.644f:3.017f)+.132f*sin(3*a+k*1.4f),-.41f},
     (.043f+.098f*g)*(party?1.24f:1.f),.37f*sin(a+2*k),k==1?0xfff8d8:0xffcd32);
  }
 }
}
int main(int argc,char**argv){
 if(argc<8){fprintf(stderr,"USAGE: render action width height frames start count supersampling > pixels.rgba\n");return 1;}
 int w=atoi(argv[2]),h=atoi(argv[3]),n=atoi(argv[4]),start=atoi(argv[5]),count=atoi(argv[6]),ss=atoi(argv[7]);
 W=w*ss;H=h*ss;scaleP=min(W/4.78f,H/4.135f);
 tris.reserve(180000);
 for(int i=start;i<start+count;i++){scene(argv[1],i/(float)n);render(w,h,ss,stdout);}
}
