#include "Rte_Producer.h"
void Producer_Run(void){ uint16 a,b; (void)Rte_Read_External_In_Value(&a); (void)Rte_Read_Feedback_inp_Value(&b); (void)Rte_Write_Feedback_Value(a+b); }
