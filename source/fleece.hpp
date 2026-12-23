#pragma once
// Repeatable wool batts. Curly fibers in several lengths, tacked to object coordinates.
uint32_t scatter(uint32_t v){v^=v>>16;v*=0x7feb352du;v^=v>>15;v*=0x846ca68bu;return v^(v>>16);}
float uni(uint32_t s){return (scatter(s)>>8)*(1.f/16777216.f);}
constexpr int TEX=512;
float wool[TEX*TEX],field[TEX*TEX];
int indexOf(int a,int b){return (a&511)+((b&511)<<9);}
float bilerp(float *data,float x,float y){
 int a=(int)floorf(x),b=(int)floorf(y);
 float u=x-a,v=y-b;
 return mix(mix(data[indexOf(a,b)],data[indexOf(a+1,b)],u),mix(data[indexOf(a,b+1)],data[indexOf(a+1,b+1)],u),v);
}
void makeWool(){
 for(int i=0;i<TEX*TEX;i++) field[i]=uni(i+127)-.5;
 for(int i=0;i<TEX*TEX;i++){
  int x=i%512,y=i/512;
  wool[i]=field[i]*.21f+.167f*bilerp(field,x*.5f,y*.5f)+.151f*bilerp(field,x*.25f,y*.25f)+.087f*bilerp(field,x*.125f,y*.125f)+.06f*bilerp(field,x*.0625f,y*.0625f);
 }
 uint32_t s=85673;
 for(int t=0;t<72000;t++){
  float x=uni(s++)*512,y=uni(s++)*512,a=uni(s++)*TAU;
  int length=6+uni(s++)*18;
  float bend=(uni(s++)-.5f)*.31f;
  float energy=(uni(s++)-.45f)*(.215f+uni(s++)*.175f);
  for(int i=0;i<length;i++){
   int ix=floorf(x),iy=floorf(y);
   float k=energy*min(1.f,min(i,length-i)*.46f);
   for(int j=0;j<2;j++)for(int l=0;l<2;l++){
    float w=(1-abs(x-ix-j))*(1-abs(y-iy-l));
    auto &d=wool[indexOf(ix+j,iy+l)];d=mix(d,k,w*.6f);
   }
   a+=bend+.24f*(uni(s++)-.5f);
   x+=cosf(a)*.87f;y+=sinf(a)*.87f;
  }
 }
}
float fibres(float a,float b){
 return (bilerp(wool,a*334.f,b*334.f)-.015f)*1.34f + (bilerp(wool,a*122+28,b*122-24)-.015f)*.49f
 + (bilerp(field,a*24-8,b*24+41))*.061f + (bilerp(field,a*90-88,b*90+4))*.075f;
}
