#include "plush.hpp"
#include "props.hpp"
float pulse(float t,float a,float w){float d=abs(t-a);d=min(d,1.f-d);return 1-ease((d-w*.33f)/(w*.67f));}
V pt(float x,float y,float z=0){return V{(x-367.f)/207.f,(710.f-y)/207.f,z};}
void scene(string m,float t){
 tris.clear();feet.clear();centerY=1.625f;
 float a=TAU*t;
 const bool gateway=m=="gateway",idle=m=="idle",login=m=="login",privacy=m=="privacy";
 const bool headset=m=="refund",happy=m=="success",error=m=="error",play=m=="playground",thinking=m=="thinking";
 const bool sitter=gateway||idle;
 bool propMode=!(sitter||login||privacy||headset||happy||error||play||thinking);
 float blink=max(pulse(t,.217f,.022f),pulse(t,.806f,.025f));
 if(error||idle)blink=max(blink,pulse(t,.292f,.019f));
 float look=.83f*sin(a)+.17f*sin(3*a),up=.7f*sin(2*a);
 float breathe=.038f*sin(2*a)+.011f*sin(4*a);
 float wag=sin(4*a)*.046f+sin(2*a)*.065f;
 float x=-.353f+.064f*sin(a),y=breathe,roll=.098f+.074f*sin(2*a);
 float yaw=.21f+.159f*sin(a),pitch=.023f*sin(2*a);
 float raise=0, greet=0, liftL=0,liftR=0,chat=0;
 float kickL=powf(.5f-.5f*cos(3*a),2),kickR=powf(.5f-.5f*cos(2*a),2);
 float easeCos=.5f-.5f*cos(a);
 if(sitter){
   greet=gateway?pulse(t,.566f,.285f):0;
   float lean=idle?.56f:1;
   x=lean*(.056f*sin(a)-.106f*greet);
   y=lean*breathe;
   roll=lean*(.074f*sin(2*a)+.156f*easeCos);
   yaw=lean*(.110f*sin(a)+.278f*greet);
   pitch=.032f*sin(2*a)-greet*.058f;
   liftL=(idle?.126f:.261f)*kickL;
   liftR=(idle?.057f:.161f)*kickR;
 }else if(login){
   greet=.5f+.5f*sin(a);
   x+=.04f; yaw-=.123f;roll=.077f+.125f*cos(2*a);
   liftR=.158f*kickR;liftL=.082f*kickL;
 }else if(privacy){
   yaw=.193f+.106f*sin(a);
   roll=.125f+.105f*sin(a);pitch=.083f+.063f*cos(2*a);
   blink=.945f;
   liftL=.087f*kickR;liftR=.073f*kickL;
 }else if(happy){
   raise=.143f*kickR;
   y+=raise;
   liftL=.145f*kickL;liftR=.123f*kickR;
   roll+=sin(a)*.106f; pitch=-.024f*wave(a);
 }else if(headset){
   chat=.12f+.85f*wave(9*a+sin(2*a))*(1-pulse(t,.556f,.132f));yaw=.194f+.167f*sin(2*a);pitch+=.055f*sin(a*4);
   liftL=.108f*kickL;
 }else if(play||thinking){
   float w=play?2.f:3.f;
   up=cos(a*w);look=sin(w*a);yaw=.19f+.207f*look;
   pitch=-.084f+.049f*sin(4*a);y-=.212f;
   liftR=.12f*kickL;liftL=.1f*kickR;
 }else if(error){
   roll=-.016f+.14f*cos(2*a);
   pitch=.009f-.087f*cos(2*a);
   liftR=.072f*kickL;
 }else if(propMode){
   roll+=.073f*cos(2*a);
   yaw=.376f+.148f*sin(2*a);
   look=.5f+.5f*cos(2*a);
   x-=.127f;
   liftL=.095f*kickL;liftR=.061f*kickR;
 }
 V c=pt(441,334)+V{x,y,0};
 shadowX=c.x;shadowY=c.y-1.087f-raise;shadowS=1;groundLift=raise;
 T B=move(c)*rz(-.102f+roll)*rx(.263f+pitch)*ry(-.193f+yaw);
 B.y=B.y*(1+.013f*sin(2*a));
 layer=1;body(B);
 layer=2;crown(B,2*a+.18f*sinf(4*a));
 layer=4;face(B,blink,look,up,chat);
 layer=6;
 if(sitter){
   leg(-1,B({-.727f,-.683f,.344f}),pt(90,516,.997f)+V{.073f*sin(2*a),liftL,.219f*kickL},.44f-.216f*kickL,-.816f+.236f*kickL,liftL);
   leg(1,B({.632f,-.767f,.68f}),pt(528,658,1.37f)+V{.084f*sin(2*a),liftR,.104f*sin(a)},-.125f+wag,.13f+.175f*sin(a),liftR);
 }else{
   float h=(play||thinking)?.042f:.005f;
   leg(-1,c+V{-.62f,-.838f,.527f},V{-.996f+.069f*sin(a)+x*.16f,.297f+h+raise+liftL,1.376f+.14f*sin(a)},.21f+wag,-.27f+.18f*wave(2*a),raise+liftL);
   leg( 1,c+V{ .678f,-.854f,.537f},V{ .969f+.098f*sin(2*a)+x*.21f,.217f+h+raise+liftR,1.476f+.14f*cos(2*a)},-.22f+wag,.12f+.145f*wave(3*a),raise+liftR);
 }
 layer=7;
 if(sitter){
    V hand=pt(262,152,.545f)+V{x+.08f*sin(2*a),y+.029f*sin(a*3),.061f*sin(a)};
    V elbow=pt(96,259,.35f)+V{x+.041f*sin(a*2),y+.086f*sin(a*2),.024f*sin(a)};
    hand=mix(hand,V{-1.436f+.182f*sin(5*a),2.608f+.136f*cos(5*a),.913f},greet);
    elbow=mix(elbow,V{-1.469f+.11f*sin(4*a),1.682f,.64f},greet);
    arm(B({-1.091f,-.094f,.044f}),elbow,hand,.164f);
    float high=idle?0:.411f*kickR;
    arm(B({.91f,-.23f,.66f}),pt(628,478,1.03f)+V{x+.067f*sin(2*a)+.17f*greet,y,.05f*sin(a)},
      pt(629,592,1.132f)+V{x+.048f*sin(3*a)+high*.62f+.23f*greet,y+high,.127f*sin(3*a)},.165f);
 }else if(privacy){
   for(int k:{-1,1}){
     V hand=B({.303f*k,.018f+.045f*sin(2*a+k),1.343f});
     arm(B({k*.964f,-.117f,.392f}),B({k*1.392f,-.848f,1.134f}),hand,.202f);
     ell(B,{k*.307f,.04f+.032f*sin(2*a+k),1.27f},{.315f,.347f,.169f},shadeRed,.88f,42);
   }
 }else if(login||happy){
   for(int k:{-1,1}){
     float w=sin(a*5+k*.54f);
     float above=(k<0&&!happy)?.5f-.5f*cos(a):1;
     V high={k*(1.487f+.175f*w),2.548f+.233f*cos(3*a)+raise,.434f};
     V low={k*(1.402f+.091f*sin(3*a)),1.126f+.142f*sin(3*a),.734f};
     arm(B({k*1.056f,.017f,.207f}),mix(V{k*1.526f,1.186f,.374f},V{k*1.667f,1.855f-.055f*w,.531f},above),mix(low,high,above));
   }
   if(happy)for(int j=0;j<20;j++){
     float f=fmod(t*2+.937f+.023f*(j%5),1.f);
     float h=2.055f+4*f*(1-f)*(1.18f+.299f*cos(j*2.66f))-1.42f*f*f;
     float w=(j%2?1.f:-1.f)*(1.085f+.694f*f+.103f*cos(j*2.73f));
     Mat colors[]={blue,yellow,leaf,cream,Mat(0xd880ae)};
     float r=.064f*ease(f*7)*ease((1-f)*6);
     if(r>.001f)ell(move({w,h,-.28f})*rz(f*7+j)*ry(f*8),{},{r*.50f,r,r*.38f},colors[j%5],.53f,10);
   }
 }else if(headset){
   auto band=[](float q){float phi=q*PI;return V{1.212f*cos(phi),.091f+.968f*sin(phi),.061f};};
   ribbonTube(B,band,.054f,.054f,deep,12,42);
   for(int k:{-1,1}){
     ell(B,{k*1.194f,-.015f,.092f},{.17f,.31f,.26f},deep,.784f,38);
     ell(B,{k*1.305f,-.019f,.089f},{.108f,.222f,.207f},Mat(0x435849),.812f,28);
   }
   tube(B,{1.252f,-.071f,.238f},{1.087f,-.77f,1.07f},{.413f,-.607f,1.039f},.032f,deep,.029f,14,32);
   ell(B,{.408f,-.611f,1.064f},{.133f,.066f,.074f},deep,.84f);
   arm(B({-.984f,-.272f,.433f}),B({-1.723f,-.813f,.58f}),B({-1.295f,-.131f+.053f*cos(3*a),.442f}));
   arm(c+V{1.045f,-.26f,.31f},c+V{1.527f,-.66f,.866f},c+V{1.581f+.102f*sin(2*a),-.193f+.402f*cos(3*a),.991f});
 }else if(play||thinking){
   for(int k:{-1,1}){
    float f=cos(6*a)*k;
    arm(c+V{k*1.081f,-.146f,.303f},c+V{k*1.58f,-.756f,.661f},V{k*1.57f,1.63f+.089f*f,.961f});
   }
   for(int k=0;k<3;k++){
     float f=a*2+TAU*k/3.f;
     V pos={1.59f*cos(f),2.007f+1.219f*abs(sin(f)),.813f};
     if(thinking)pos={(k-1)*.342f,3.211f+.067f*sin(4*a+k*1.54f),.6f};
     ball({},pos,.129f+.009f*sin(2*f),k==0?gold:k==1?blue:leaf,26);
   }
 }else if(error){
   for(int k:{-1,1}){
     arm(c+V{k*1.035f,-.19f,.403f},c+V{k*1.505f,-.663f,.608f},c+V{k*(1.562f+.086f*sin(2*a)),.027f+.386f*cos(2*a+.33f*k),.663f});
   }
   T sign=move({-1.274f+.060f*sin(2*a),2.924f+.092f*sin(3*a),.433f})*rz(.174f*sin(2*a)-.219f);
   rod(sign,{0,.22f,0},{0,-.042f,0},.068f,gold);
   ball(sign,{0,-.225f,0},.067f,gold);
 }else{
   V hand={1.444f+.078f*cos(2*a),1.405f+.184f*sin(3*a),.638f};
   arm(c+V{1.018f,-.105f,.5f},V{1.267f,.858f,.701f},hand);
   arm(c+V{-1.033f,-.152f,.471f},c+V{-1.51f,-.616f,.628f},c+V{-1.439f+.099f*sin(3*a),-.461f+.284f*cos(2*a),.81f});
   prop(m,a,kickR,hand,0);
 }
}
int main(int argc,char**argv){
 if(argc<8){fprintf(stderr,"Usage: render action width height frames start count supersampling > pixels.rgba\n");return 1;}
 int w=atoi(argv[2]),h=atoi(argv[3]),n=atoi(argv[4]),start=atoi(argv[5]),count=atoi(argv[6]),ss=atoi(argv[7]);
 bool sitterPose=string(argv[1])=="gateway"||string(argv[1])=="idle";W=w*ss;H=h*ss;scaleP=min(W/4.13f,H/(sitterPose?3.70f:3.85f));
 tris.reserve(100000);makeWool();
 for(int i=start;i<start+count;i++){scene(argv[1],i/(float)n);render(w,h,ss,stdout);}
}
